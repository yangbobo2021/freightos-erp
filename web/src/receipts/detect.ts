// SPDX-FileCopyrightText: 2026 yangbobo2021
// Financial correspondence must be reviewed locally. Ordinary questions keep their query path.
export function isPayerLetter(text: string) {
  const value = text.normalize("NFKC")
  if (!value || /[?？]|查一下|查账|查询|\b(?:how|when|who|where|what|why)\b/i.test(value)) return false
  const reference =
    /^(?:(?:payment|remittance|transfer|bank)\s*(?:ref(?:erence)?\.?|no\.?|id)|(?:付款|支付|转账|汇款)(?:参考号?|编号|流水号?))[\s:#=]/im
  const item = /^(?:账单|发票|invoice\b|inv\b|bill\b)/im
  const money =
    /^(?:total\b|amount\b|payment amount\b|paid on\b|payer\b|remitter\b|(?:付款|汇款|实付|转账)(?:日期|金额|总额|人|方)|合计)/im
  const lines = value
    .split(/\r?\n/)
    .map((s) => s.trim())
    .join("\n")
  return reference.test(lines) && item.test(lines) && money.test(lines)
}
