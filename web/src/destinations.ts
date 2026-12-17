// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "./labels"
import type { Phrase } from "./work/types"

export type Place = {
  key: string
  path: string
  name: Phrase
  kind: Phrase
  context?: Phrase
  terms?: string[]
}

const compact = (s: string) =>
  s
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, "")

export function findDestinations(places: Place[], t: T, input: string) {
  const needle = compact(input)
  if (!needle && input.trim()) return []
  const words = input.toLowerCase().split(/\s+/u).map(compact).filter(Boolean)
  const results = places.flatMap((d) => {
    const title = d.name.map(compact)
    const context = (d.context || []).map(compact)
    const aliases = (d.terms || []).filter(Boolean).map(compact)
    const tokens = [...title, ...aliases, ...context, ...d.kind.map(compact)]
    const score =
      !needle || title.includes(needle)
        ? 0
        : aliases.includes(needle)
          ? 1
          : title.some((v) => v.startsWith(needle))
            ? 2
            : title.some((v) => v.includes(needle))
              ? 3
              : aliases.some((v) => v.includes(needle))
                ? 4
                : words.every((w) => tokens.some((v) => v.includes(w)))
                  ? 5
                  : -1
    return score < 0
      ? []
      : [
          {
            score,
            path: d.path,
            title: d.kind,
            number: t(...d.name),
            label: d.context ? t(...d.context) : "",
            reference: "",
            kind: "place",
            more: false,
          },
        ]
  })
  return results.sort((a, b) => a.score - b.score)
}
