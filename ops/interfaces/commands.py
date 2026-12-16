# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bind explicit, local transactional operations to existing application handlers.

No URL resolution or second HTTP request. Each binding shares the business method
with the original form and uses a closed input schema. Uploads use their own
intake endpoint first. Network delivery and model dispatch cannot be bound here.
"""

from copy import copy, deepcopy
from functools import lru_cache

from django.http import QueryDict
from django.utils.datastructures import MultiValueDict
from rest_framework import serializers as s
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from .. import product
from ..access import Conflict, require
from ..actions.definition import Action, check_shape, schema
from ..arrival import Instruction
from ..billing import credits, service
from ..billing.views import Bills
from ..boards.base import BOARDS, resolve
from ..commercial import Quotes, Rates
from ..correspondence import Input
from ..directory.parties import Customers
from ..documents import Documents, Inbound
from ..explore.concepts import Definition as ConceptDefinition
from ..finance import Charges
from ..foundation.roles import COMMERCIAL
from ..freight import Cargo, Legs
from ..ledger import AllocationRequest, Remittances
from ..models import Stage
from ..movement import CostStage
from ..payables.service import Commit
from ..payables.views import Packets
from ..quality import effort
from ..rfq import actions as enquiry
from ..rfq import buying
from ..rfq.views import Enquiries
from ..sales import offers
from ..semantics.catalogue import SUBJECTS
from ..transport import Consols, Containers, Shipments
from ..workflow import Tasks
from .concepts import Concepts

CONTROLLERS = {
    "concepts": Concepts,
    "customers": Customers,
    "inbox": Inbound,
    "rfqs": Enquiries,
    "quotes": Quotes,
    "rates": Rates,
    "shipments": Shipments,
    "consols": Consols,
    "containers": Containers,
    "tasks": Tasks,
    "cargo": Cargo,
    "legs": Legs,
    "documents": Documents,
    "charges": Charges,
    "bills": Bills,
    "remittances": Remittances,
    "payables": Packets,
}


class Explanation(s.Serializer):
    reason = s.CharField(max_length=300)


class Acceptance(s.Serializer):
    opportunity_version = s.IntegerField(required=False)
    evidence = s.CharField(max_length=300)


class Review(s.Serializer):
    decision = s.ChoiceField(choices=["approved", "rejected"])
    note = s.CharField(max_length=500, required=False, allow_blank=True)


class Verify(s.Serializer):
    fields = s.DictField()
    proposal = s.IntegerField(required=False, allow_null=True)
    scans = s.ListField(required=False)
    scan_confirmed = s.DictField(required=False)


class DocumentReview(Verify):
    note = s.CharField(required=False, max_length=300, allow_blank=True)


class EnquiryReview(Verify):
    customer = s.IntegerField(required=False, allow_null=True)
    confirmed = s.ListField(required=False)
    recall = s.DictField(required=False, allow_null=True)


class Paper(s.Serializer):
    shipment = s.IntegerField()
    kind = s.CharField()
    filename = s.CharField(required=False)
    text = s.CharField(max_length=60000)


class Delivery(Acceptance):
    stage = s.ChoiceField(choices=Stage.choices)
    occurred_on = s.DateField()


class Timing(Acceptance):
    kind = s.ChoiceField(choices=("depart", "arrive"))
    when = s.DateTimeField()


class Invoice(s.Serializer):
    invoice = s.CharField(max_length=100)
    due_on = s.DateField()
    issue_on = s.DateField(required=False)


class Classification(Explanation):
    cost_stage = s.ChoiceField(choices=CostStage.choices)


class Paid(s.Serializer):
    amount = s.DecimalField(17, 3)
    paid_on = s.DateField()
    reference = s.CharField(max_length=100)


class Undo(Explanation):
    payment = s.IntegerField()


class Decision(Explanation):
    decision = s.ChoiceField(choices=("approve", "reject", "withdraw"))


class Complete(s.Serializer):
    resolution = s.CharField(max_length=300)


class SupplierSubmission(Commit):
    document = s.DictField()


class QuoteBasis(s.Serializer):
    enquiry_version = s.IntegerField(required=False)
    rate_version = s.IntegerField(required=False)
    opportunity = s.IntegerField(required=False)
    opportunity_version = s.IntegerField(required=False)


MUTATIONS = {
    "rfqs": [
        (
            "source",
            "登记供应商询价|Log supplier request",
            buying.Enquire,
            "已核对货量与联络凭据|Verified cargo and contact",
            "confirm",
            "rfqs.withdraw",
        ),
        (
            "bid",
            "登记供应商答复|Record supplier response",
            buying.Reply,
            "待回复的供应商询价|Pending supplier enquiry",
            "confirm",
            "rfqs.withdraw",
        ),
        (
            "withdraw",
            "撤销采购依据|Withdraw supplier request",
            buying.Request,
            "无引用中的有效报价|No open quote uses the bid",
        ),
        (
            "select",
            "按回价起草报价|Draft quote from bid",
            buying.Select,
            "回价可用且满足时效|Current bid and feasible delivery",
            "review_required",
            "quotes.void",
        ),
        (
            "assign",
            "分派询价|Assign enquiry",
            enquiry.Assign,
            "有效商务人员与当前责任|Eligible rep and live assignment",
            "confirm",
            "rfqs.assign",
        ),
        (
            "contact",
            "登记沟通|Record contact",
            enquiry.Contact,
            "实际联系或内部跟进|Recorded contact or internal follow-up",
        ),
        (
            "promise",
            "调整报价承诺|Change quote deadline",
            enquiry.Promise,
            "首次出具前，延期须主管|Before issue, lead required for extension",
        ),
        (
            "loss",
            "登记询价流失|Record lost enquiry",
            enquiry.Loss,
            "核实结论和待作废报价|Check outcome and affected quotes",
            "confirm",
            "rfqs.reopen",
        ),
        (
            "reopen",
            "重开询价|Reopen enquiry",
            enquiry.Reopen,
            "主管核实新依据|Lead verifies new evidence",
            "lead",
        ),
    ],
    "inbox": [
        ("create", "登记委托|Register enquiry", Input, "未重复的来件|Unique request"),
        (
            "review",
            "核对委托|Verify enquiry",
            EnquiryReview,
            "逐一确认来源差异|Resolve source conflicts",
            "confirm",
            "inbox.review",
        ),
        ("archive", "归档来件|Archive enquiry", Explanation, "无有效报价|No active quote"),
    ],
    "quotes": [
        (
            "review",
            "审批报价|Review quote",
            Review,
            "草稿有效，重核运价和履约条件|Current draft, pricing and service terms",
            "lead",
            "quotes.void",
        ),
        (
            "issue",
            "登记已出具报价|Record issued quote",
            offers.Issue,
            "已批准的对客版本|Approved customer copy",
            "confirm",
            "quotes.respond",
        ),
        (
            "respond",
            "登记客户答复|Record response",
            offers.Reply,
            "已出具且可答复|Issued, awaiting reply",
        ),
        ("discontinue", "结束报价跟进|Stop follow-up", Explanation, "报价未成交|Not won"),
        (
            "accept",
            "确认成交并建票|Accept and open shipment",
            Acceptance,
            "已有审批和客户依据，且未过期|Approved, in date with customer evidence",
            "approved",
            "shipments.advance",
        ),
        ("void", "撤销报价|Void quote", Explanation, "报价未成交|Not won"),
    ],
    "concepts": [
        (
            "create",
            "发布企业口径|Publish concept",
            ConceptDefinition,
            "主管核对范围、版本与样本|Lead verifies scope, version and sample",
            "lead",
            "concepts.retire",
        ),
        (
            "publish",
            "修订企业口径|Revise concept",
            ConceptDefinition,
            "原版本有效并重核业务口径|Recheck the current version and definition",
            "lead",
            "concepts.publish",
        ),
        (
            "retire",
            "停用企业口径|Retire concept",
            Explanation,
            "已发布的当前版本|Current published version",
            "lead",
        ),
    ],
    "shipments": [
        (
            "effort",
            "记录单票人工投入|Record job effort",
            effort.Log,
            "本人实际工作和依据|Own reported work and basis",
            "confirm",
            "shipments.void_effort",
        ),
        (
            "void_effort",
            "更正人工投入|Void reported effort",
            effort.Void,
            "本人或主管并核对版本|Reporter or supervisor and current revision",
        ),
        (
            "advance",
            "登记运输节点|Post milestone",
            Delivery,
            "节点顺序、职责、时间与交付条件|Transition, role, date and delivery checks",
            "stage",
        ),
        (
            "change_term",
            "更新要求到达日|Revise requested arrival",
            Instruction,
            "核对客户凭据|Customer evidence",
            "confirm",
            "shipments.change_term",
        ),
    ],
    "containers": [
        ("release", "确认还箱|Confirm return", Explanation, "已完成交付|Delivery requirements met")
    ],
    "legs": [
        (
            "event",
            "登记分段发到|Record leg movement",
            Timing,
            "发到顺序和运输依据|Chronology and movement evidence",
        ),
        ("void", "作废分段|Void leg", Explanation, "可撤销的运输段|Reversible leg"),
    ],
    "cargo": [("void", "作废货物明细|Void cargo line", Explanation, "可调整的货物|Editable cargo")],
    "tasks": [
        ("accept", "接手任务|Accept assignment", s.Serializer, "任务已分派给本人|Assigned to you"),
        (
            "complete",
            "完成任务|Complete task",
            Complete,
            "未结束且不要求专门处理|Open general task",
        ),
    ],
    "documents": [
        ("create", "登记文本单证|Register text document", Paper, "单票仍开放|Open shipment"),
        (
            "review",
            "复核单证|Review document",
            DocumentReview,
            "核对识别冲突和版本|Check reading conflicts and version",
            "confirm",
            "documents.review",
        ),
        (
            "archive",
            "归档单证|Archive document",
            Explanation,
            "未被有效签发记录锁定|Not locked by issuance",
        ),
    ],
    "charges": [
        (
            "classify",
            "标记费用环节|Classify charge",
            Classification,
            "有效单票费用及分类依据|Live job charge with supporting evidence",
            "finance",
            "charges.classify",
        ),
        (
            "invoice",
            "登记发票|Post invoice",
            Invoice,
            "未锁定的可开账费用|Eligible unlocked estimate",
            "finance",
            "charges.void",
        ),
        (
            "pay",
            "登记收付并核销|Record and allocate payment",
            Paid,
            "已开账、未结清、额度足够|Posted open balance",
            "finance",
            "charges.reverse",
        ),
        (
            "reverse",
            "冲销核销|Reverse allocation",
            Undo,
            "未冲销，不属于受限整笔|Unreversed eligible allocation",
            "lead",
        ),
        (
            "void",
            "作废费用|Void charge",
            Explanation,
            "未核销且允许手工处理|No active allocations or upstream locks",
            "lead",
        ),
    ],
    "bills": [
        (
            "create",
            "起草账单|Draft bill",
            service.Form,
            "同结算方、收付方向与币种|Same party, side and currency",
            "review_required",
            "bills.cancel",
        ),
        (
            "edit",
            "修改账单|Revise bill",
            service.Form,
            "草稿或退回，行版本有效|Current draft or returned lines",
            "review_required",
            "bills.cancel",
        ),
        (
            "submit",
            "账单送审|Submit bill",
            s.Serializer,
            "草稿及费用仍有效|Draft and charges still current",
            "review_required",
            "bills.cancel",
        ),
        (
            "approve",
            "审核并记账|Approve and post bill",
            s.Serializer,
            "待审核且非本人制单|Awaiting review by a different operator",
            "independent",
            "bills.credit",
        ),
        (
            "reject",
            "退回制单人|Return bill",
            Explanation,
            "待审核且非本人制单|Awaiting independent review",
            "independent",
            "bills.edit",
        ),
        ("cancel", "撤销账单|Cancel bill", Explanation, "满足账单撤回条件|Eligible for withdrawal"),
        (
            "credit",
            "发起更正|Request credit",
            credits.RequestCredit,
            "有效账单、未锁定账期|Issued bill and open period",
            "review_required",
            "bills.decide",
        ),
        (
            "decide",
            "裁决账单更正|Decide credit",
            Decision,
            "当前更正申请和分权审核|Pending credit and separation of duties",
            "independent",
        ),
    ],
    "remittances": [
        (
            "create",
            "登记收付款|Post remittance",
            AllocationRequest,
            "核对金额、币种与未结余额|Amount, currency and open balances",
            "finance",
            "remittances.reverse",
        ),
        (
            "reverse",
            "冲回整笔收付|Reverse remittance",
            Explanation,
            "仍有有效核销|Active allocations",
            "lead",
        ),
    ],
    "payables": [
        (
            "submit",
            "供应商对账送审|Submit supplier match",
            SupplierSubmission,
            "原件、候选与选择一致|Consistent document and allocation",
            "review_required",
            "bills.cancel",
        )
    ],
}


def roles(view, verb):
    return tuple(view.action_roles.get(verb, view.write_roles))


@lru_cache(maxsize=1)
def bindings():
    out = {}

    def add(definition):
        if definition.code in out:
            raise RuntimeError(definition.code)
        out[definition.code] = definition

    def bind(kind, verb, title, form, condition, approval="confirm", correction=""):
        add(
            Action(
                kind,
                verb,
                title,
                roles(CONTROLLERS[kind], verb),
                condition,
                approval,
                correction,
                form,
                creates=verb == "create",
            )
        )

    for kind in (
        "customers",
        "quotes",
        "rates",
        "shipments",
        "consols",
        "containers",
        "tasks",
        "cargo",
        "legs",
        "charges",
    ):
        zh, en = (SUBJECTS[kind].title if kind in SUBJECTS else "运价|Rate").split("|")
        bind(
            kind,
            "create",
            f"新增{zh}|Create {en}",
            None,
            "关联记录须有效|Valid related records",
            "review_required" if kind == "quotes" else "confirm",
            {
                "charges": "charges.void",
                "quotes": "quotes.void",
                "cargo": "cargo.void",
                "legs": "legs.void",
            }.get(kind, ""),
        )
        if kind != "charges":
            bind(
                kind,
                "partial_update",
                f"修改{zh}|Update {en}",
                None,
                "业务允许修改且版本一致|Editable current version",
                "review_required" if kind == "quotes" else "confirm",
                kind + ".partial_update",
            )
    for kind, items in MUTATIONS.items():
        for item in items:
            bind(kind, *item)
    # Only the closed set of base forwarding boards. Their own read and write rules remain active.
    for slug in sorted(product.BASE):
        board = BOARDS[slug]
        for cmd in board.commands.values():
            if not cmd.preview:
                add(
                    Action(
                        slug,
                        cmd.code,
                        cmd.title,
                        tuple(cmd.roles or board.write),
                        "按当前状态、原申请和凭据复核|Check current state, request and evidence",
                        "board",
                        board=True,
                        creates=cmd.create,
                    )
                )
    return out


def for_member(request):
    role = request.member.role
    for cmd in bindings().values():
        if role not in cmd.roles:
            continue
        if cmd.board:
            board = BOARDS[cmd.kind]
            if not product.permitted(request.workspace, board) or role not in board.read:
                continue
        elif CONTROLLERS[cmd.kind].commercial_only and role not in COMMERCIAL:
            continue
        yield cmd


def lookup(request, code):
    command = bindings().get(code) if isinstance(code, str) else None
    if not command:
        raise NotFound()
    require(request, command.roles)
    if command not in for_member(request):
        raise PermissionDenied()
    return command


class Invocation:
    """Data and live authority used by both preview and commit. No inherited query string."""

    def __init__(self, request, command, data, version):
        self.data = deepcopy(data)
        self.method = "PATCH" if command.verb == "partial_update" else "POST"
        self.user = request.user
        self.member = request.member
        self.workspace = copy(request.workspace)
        self.commercial = request.commercial
        self.path = request.path
        self.query_params = QueryDict()
        self.GET = self.query_params
        self.POST = QueryDict()
        self.FILES = MultiValueDict()
        self.headers = {"If-Match": str(version)} if version else {}
        self.content_type = "application/json"
        self.auth = request.auth
        self.LANGUAGE_CODE = getattr(request, "LANGUAGE_CODE", "zh")


def controller(req, command, target):
    view = CONTROLLERS[command.kind]()
    view.action = command.verb
    view.detail = not command.creates
    view.request = req
    view.args = ()
    view.kwargs = {} if command.creates else {"pk": target}
    view.format_kwarg = None
    view.mutating = True
    product.check_access(req.workspace, view, None)
    if view.commercial_only:
        require(req, COMMERCIAL)
    require(req, roles(type(view), view.action))
    view.check_permissions(req)
    return view


def fields(view, command):
    form = command.form() if command.form else view.get_serializer()
    result = schema(form.fields, command.verb == "partial_update")
    if command.code == "quotes.create":
        result += schema(QuoteBasis().fields)
    return result


def board_field(field):
    result = field.public()
    result.update(key=field.key, title=result["label"], type=field.kind)
    if field.children:
        result["fields"] = [board_field(child) for child in field.children]
    return result


def form(request, command, target=None):
    req = Invocation(request, command, {}, None)
    if (target is None) != command.creates:
        raise ValidationError("动作目标与应办业务不一致。")
    if command.board:
        board = resolve(req, command.kind)
        obj = board.obj(target or 0)
        active = board.action(command.verb, obj)
        params = [board_field(f) for f in active.inputs(board, obj)]
    else:
        view = controller(req, command, target)
        view.mutating = False
        obj = None if command.creates else view.get_object()
        params = fields(view, command)
    return dict(**command.public(), parameters=params, current=obj.version if obj else None)


def run(request, command, target, version, arguments):
    req = Invocation(request, command, arguments, version)
    if (target is None) != command.creates or (version is None) != command.creates:
        raise ValidationError("动作目标与应办业务不一致。")
    if command.board:
        board = resolve(req, command.kind)
        obj = board.obj(target or 0)
        if obj and obj.version != version:
            raise Conflict()
        active = board.action(command.verb, obj)
        check_shape(arguments, [board_field(f) for f in active.inputs(board, obj)])
        return board.perform(active, obj)
    view = controller(req, command, target)
    check_shape(arguments, fields(view, command))
    if not command.creates and view.get_object().version != version:
        raise Conflict()
    method = getattr(view, command.verb)
    response = method(req, **view.kwargs)
    if not 200 <= response.status_code < 300:
        raise ValidationError(response.data)
    return response.data
