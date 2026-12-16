// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"

const failureNames: Record<string, [string, string]> = {
  authentication: [
    "密钥验证失败，请管理员检查密钥。",
    "Authentication failed. Ask an administrator to check the key.",
  ],
  key_type: ["需要智谱标准 API 密钥。", "A Zhipu standard API key is required."],
  access: ["模型或接口未授权。", "Model or endpoint access denied."],
  balance: ["标准服务账户余额不足。", "Insufficient standard API credit."],
  limit: ["模型用量或速率受限。", "Model usage or rate limit reached."],
  content: ["模型服务拒绝处理本次内容。", "The provider declined this request."],
  request: ["模型无法接受本次输入。", "The provider rejected this input."],
  wrong_model: ["返回模型不符，已丢弃。", "Unexpected model. Response discarded."],
  invalid: ["模型答复未通过校验。", "The model response failed validation."],
  incomplete: ["模型答复不完整。", "Incomplete model response."],
  format: ["模型返回的内容不符合约定格式。", "The reply did not match the required format."],
  tool: [
    "模型建议的工具不适用于本次问题，未调用该工具。",
    "The proposed tool was not applicable and was not used.",
  ],
  goal_coverage: [
    "回查遗漏了业务目标或引用了其他目标，已保留初次核实的结果。",
    "The review missed a goal or referenced another goal. Original results retained.",
  ],
  passage_coverage: [
    "回查引用的原话编号无法与本轮问题对应，已保留初次核实的结果。",
    "The review referenced an invalid question passage. Original results retained.",
  ],
  parameters: [
    "模型建议的参数超出本次问题的范围或彼此冲突。",
    "The proposed parameters conflict or exceed the request.",
  ],
  permission: ["当前授权不允许采用这项建议。", "Current permissions do not allow this proposal."],
  evidence: [
    "模型没有提供核实这项回答所需的依据。",
    "The proposal lacks the evidence needed to verify this answer.",
  ],
  conflict: [
    "模型答复与可核实的事实或办理记录不符。",
    "The reply conflicts with verifiable facts or actions.",
  ],
  changed: ["等待期间业务资料已变化，请重新核对。", "The source changed while waiting. Check it again."],
  unknown: ["未能确定具体失败原因。", "The failure reason could not be established."],
  timeout: ["模型响应超时。", "The model timed out."],
  unavailable: ["外部模型不可用。", "Model unavailable."],
}

const stages: Record<string, [string, string]> = {
  connection: ["服务连接", "Connection"],
  service: ["服务受理", "Provider"],
  response: ["解析返回内容", "Response parsing"],
  validation: ["答复校验", "Validation"],
  intent: ["核对工具和范围", "Tool and scope check"],
  authorisation: ["权限核对", "Permission check"],
  verification: ["事实核对", "Evidence check"],
  processing: ["处理答复", "Processing"],
}

type Issue = { diagnostic?: string | null; stage?: string | null; failure?: string | null }
export function failureMessage(t: T, issue?: Issue) {
  const key = issue?.diagnostic || issue?.failure || "unknown"
  return t(...(Object.hasOwn(failureNames, key) ? failureNames[key] : failureNames.unknown))
}

export function stageName(t: T, issue?: Issue) {
  if (!issue?.stage || !Object.hasOwn(stages, issue.stage))
    return t("未记录具体环节", "Stage not recorded")
  return t(...stages[issue.stage])
}
