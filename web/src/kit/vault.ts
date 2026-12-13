// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { RecordBook } from "./book"

// The database holds ciphertext, salt, IV, a random local handle and a concurrency counter.
// No key, account identifier or access credential is persisted here.
type Row = {
  id: string
  created: number
  revision: number
  salt: Uint8Array<ArrayBuffer>
  iv: Uint8Array<ArrayBuffer>
  cipher: ArrayBuffer
}
type Lock = Pick<Row, "id" | "created" | "revision" | "salt">
export type Label = Pick<Row, "id" | "created">
export type Vault = Lock & { key: CryptoKey; book: RecordBook }
const encoder = new TextEncoder()

async function database() {
  return new Promise<IDBDatabase>((ok, no) => {
    const request = indexedDB.open("portfold-driver", 1)
    request.onupgradeneeded = () => request.result.createObjectStore("records", { keyPath: "id" })
    request.onerror = () => no(request.error)
    request.onsuccess = () => {
      const db = request.result
      db.onversionchange = () => db.close()
      ok(db)
    }
  })
}

async function inspect<T>(select: (s: IDBObjectStore) => IDBRequest<T>) {
  const db = await database()
  try {
    return await new Promise<T>((ok, no) => {
      const tx = db.transaction("records", "readonly")
      const q = select(tx.objectStore("records"))
      tx.oncomplete = () => ok(q.result)
      tx.onabort = () => no(tx.error)
    })
  } finally {
    db.close()
  }
}

async function replace(lock: Lock, row?: Row) {
  const db = await database()
  try {
    await new Promise<void>((ok, no) => {
      const tx = db.transaction("records", "readwrite", { durability: "strict" })
      const table = tx.objectStore("records")
      const q = table.get(lock.id)
      q.onsuccess = () => {
        if ((q.result?.revision ?? 0) !== lock.revision) {
          tx.abort()
          return
        }
        if (row) table.put(row)
        else table.delete(lock.id)
      }
      tx.oncomplete = () => ok()
      tx.onabort = () =>
        no(tx.error ?? new Error("本机记录已变化，请重新解锁。 / Local records changed. Unlock again."))
    })
  } finally {
    db.close()
  }
}

async function derive(pass: string, salt: Lock["salt"]) {
  const src = await crypto.subtle.importKey("raw", encoder.encode(pass), "PBKDF2", false, ["deriveKey"])
  return crypto.subtle.deriveKey(
    { name: "PBKDF2", hash: "SHA-256", iterations: 600000, salt },
    src,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  )
}
function aad(id: string, revision: number) {
  return encoder.encode("portfold-driver-v1/" + id + "/" + revision)
}
export async function write(v: Vault, book: RecordBook): Promise<Vault> {
  const { id, salt, created, key } = v
  const revision = v.revision + 1
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const cipher = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: aad(id, revision) },
    key,
    encoder.encode(JSON.stringify(book)),
  )
  await replace(v, { id, salt, created, revision, iv, cipher })
  return { ...v, revision, book }
}
export async function create(book: RecordBook, pass: string) {
  const salt = crypto.getRandomValues(new Uint8Array(16))
  const key = await derive(pass, salt)
  return write({ key, salt, id: crypto.randomUUID(), created: Date.now(), revision: 0, book }, book)
}
export async function list(): Promise<Label[]> {
  const rows: Row[] = await inspect((s) => s.getAll())
  return rows.map(({ id, created }) => ({ id, created })).sort((a, b) => b.created - a.created)
}
export async function unlock(id: string, pass: string): Promise<Vault> {
  const row: Row = await inspect((s) => s.get(id))
  const { salt, created, revision, iv, cipher } = row
  const key = await derive(pass, salt)
  const plain = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv, additionalData: aad(id, revision) },
    key,
    cipher,
  )
  const book = JSON.parse(new TextDecoder().decode(plain)) as RecordBook
  if (book.protocol !== 1) throw Error("Unsupported offline format")
  return { id, salt, created, revision, key, book }
}
export function erase(v: Vault) {
  return replace(v)
}
