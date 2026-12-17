// SPDX-FileCopyrightText: 2026 yangbobo2021
// Parse actual TS/JSX nodes. An icon called Route or a path in a comment is
// not a business screen. A route introduced outside a classified shell is.
import { readFileSync, readdirSync } from "node:fs"
import { fileURLToPath } from "node:url"
import { join } from "node:path"
import ts from "typescript"
import { matchRoutes } from "react-router-dom"
import assert from "node:assert/strict"

const src = fileURLToPath(new URL("../src", import.meta.url))
const inventory = { panels: [], rail: [], collections: [], roles: [], portal: [], routes: [] }

function members(literal) {
  assert(ts.isObjectLiteralExpression(literal), "A static component map is required")
  const result = []
  for (const field of literal.properties) {
    assert(
      ts.isPropertyAssignment(field) && (ts.isStringLiteral(field.name) || ts.isIdentifier(field.name)),
      "Unclassified view binding",
    )
    const name = field.name.text
    assert(!result.includes(name), "Duplicate renderer " + name)
    assert(
      ![ts.SyntaxKind.NullKeyword, ts.SyntaxKind.FalseKeyword].includes(field.initializer.kind),
      "Unbound renderer " + name,
    )
    result.push(name)
  }
  return result
}

function parse(file, text) {
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true)
  const names = new Set()
  for (const statement of source.statements) {
    if (
      !ts.isImportDeclaration(statement) ||
      !["react-router-dom", "react-router"].includes(statement.moduleSpecifier.text)
    )
      continue
    const bindings = statement.importClause?.namedBindings
    if (!bindings) continue
    assert(ts.isNamedImports(bindings), "Use named router imports in " + file)
    for (const item of bindings.elements) {
      const name = (item.propertyName || item.name).text
      if (name === "Route") names.add(item.name.text)
      assert(
        ![
          "createBrowserRouter",
          "createHashRouter",
          "createMemoryRouter",
          "useRoutes",
          "RouterProvider",
          "createRoutesFromElements",
        ].includes(name),
        "Classify the new router in " + file,
      )
    }
  }
  function visit(node) {
    if (ts.isVariableDeclaration(node) && node.initializer) {
      const name = node.name.getText(source)
      if (file === "workspace.tsx" && name === "renderers") inventory.panels = members(node.initializer)
      if (file === "workspace.tsx" && name === "icons") inventory.rail = members(node.initializer)
      if (file === "client/index.tsx" && name === "modules") {
        for (const item of node.initializer.elements) {
          const fields = Object.fromEntries(
            item.properties.map((v) => [v.name.text, v.initializer.text]),
          )
          assert(fields.to && fields.permission && fields.main, "Portal page missing its own grant")
          inventory.portal.push({
            path: fields.to,
            permission: fields.permission,
            detail: !!fields.detail,
          })
        }
      }
    }
    if (
      file === "types.ts" &&
      ts.isTypeAliasDeclaration(node) &&
      ["Kind", "Role"].includes(node.name.text)
    ) {
      const values = node.type.types.map((n) => n.literal.text)
      inventory[node.name.text === "Role" ? "roles" : "collections"] = values
    }
    if (
      (ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) &&
      names.has(node.tagName.getText(source))
    ) {
      const props = node.attributes.properties
      assert(props.every(ts.isJsxAttribute), "Unclassified route properties in " + file)
      const path = props.find((p) => p.name.text === "path")?.initializer
      assert(path, "Route missing its path in " + file)
      const attr = props.find((p) => p.name.text === "element")?.initializer
      assert(attr, "Route missing its element in " + file)
      const normalized = (value) => value.getText(source).replace(/\s+/g, "")
      const id = ts.isStringLiteral(path) ? path.text : normalized(path.expression)
      inventory.routes.push([file, id])
      if (id === "pattern") assert.equal(normalized(attr.expression), "renderers[id]")
      if (id === "*")
        assert(normalized(attr.expression).startsWith("<Navigate"), "Only redirects are catchalls")
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
}

for (const file of readdirSync(src, { recursive: true })) {
  if (!/\.[cm]?[jt]sx?$/.test(file)) continue
  const text = readFileSync(join(src, file), "utf8")
  if (file === "types.ts" || text.includes("react-router")) parse(file, text)
}

// Resolve every registered path with the same matcher the client uses. Check
// the winning component too, including collisions with optional route params.
for (const { role, patterns, examples } of JSON.parse(readFileSync(0, "utf8") || "[]")) {
  const routes = patterns.map(({ id, pattern }) => ({ id, path: pattern }))
  for (const [location, expected] of examples) {
    const winner = matchRoutes(routes, location)?.at(-1)?.route?.id
    assert.equal(winner, expected, role + " " + location + " expected " + expected + " got " + winner)
  }
}
console.log(JSON.stringify(inventory))
