// Writes src/regex_ctype.blood: what glibc's locales say about every character, kept only where all
// releases from 2.17 on agree. Usage: node tools/regex_ctype.mjs CACHE_DIR
import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const dir = process.argv[2]
const versions = ['2.17', '2.19', '2.23', '2.26', '2.27', '2.28', '2.31', '2.34', '2.35', '2.36', '2.38', '2.39', '2.40', '2.41', '2.42']
const END = 0x110000

function source(version) {
  const name = Number(version.split('.')[1]) >= 27 ? 'i18n_ctype' : 'i18n'
  const file = join(dir, `${version}-${name}`)
  if (!existsSync(file)) {
    execFileSync('curl', ['-sfL', '-o', file, `https://raw.githubusercontent.com/bminor/glibc/glibc-${version}/localedata/locales/${name}`])
  }
  return readFileSync(file, 'latin1')
}

// One keyword's entry: its text without comments and line continuations.
function entry(text, keyword) {
  const lines = text.split('\n')
  let at = lines.findIndex(l => new RegExp(`^${keyword}\\s`).test(l))
  if (at < 0) throw new Error(`no ${keyword}`)
  let out = ''
  let line = lines[at].slice(keyword.length)
  for (;;) {
    const more = line.trimEnd().endsWith('/')
    if (!line.startsWith('%')) out += line.trimEnd().replace(/\/$/, '')
    else if (!more) { line = lines[++at]; continue }
    if (!more) return out
    line = lines[++at]
  }
}

function members(text, keyword) {
  const set = new Uint8Array(END)
  for (const item of entry(text, keyword).split(';')) {
    const t = item.trim()
    if (!t) continue
    const step = t.match(/^<U([0-9A-F]+)>\.\.\(2\)\.\.<U([0-9A-F]+)>$/)
    const range = t.match(/^<U([0-9A-F]+)>\.\.<U([0-9A-F]+)>$/)
    const one = t.match(/^<U([0-9A-F]+)>$/)
    if (step) for (let c = parseInt(step[1], 16); c <= parseInt(step[2], 16); c += 2) set[c] = 1
    else if (range) for (let c = parseInt(range[1], 16); c <= parseInt(range[2], 16); c++) set[c] = 1
    else if (one) set[parseInt(one[1], 16)] = 1
    else throw new Error(`${keyword}: ${t}`)
  }
  return set
}

function uppercase(text) {
  const map = new Map()
  for (const m of entry(text, 'toupper').matchAll(/\(<U([0-9A-F]+)>,<U([0-9A-F]+)>\)/g)) map.set(parseInt(m[1], 16), parseInt(m[2], 16))
  return map
}

const releases = versions.map(v => {
  const text = source(v)
  const r = { up: uppercase(text) }
  for (const k of ['alpha', 'space', 'punct', 'graph', 'print', 'cntrl', 'blank']) r[k] = members(text, k)
  return r
})
const newest = releases.at(-1)
const width = c => (c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4)

const [UNKNOWN, LETTER, SYMBOL, SPACE, OTHER, MAYBE] = ['0', '1', '2', '3', '4', '5']
function own(c) {
  const all = f => releases.every(f)
  const noSpace = all(r => !r.space[c])
  if (noSpace && all(r => r.alpha[c] && r.graph[c] && r.print[c] && !r.punct[c] && !r.cntrl[c] && !r.blank[c])) return LETTER
  if (all(r => !r.alpha[c])) {
    if (all(r => r.space[c])) return SPACE
    if (!noSpace) return UNKNOWN
    if (all(r => r.punct[c] && r.graph[c] && r.print[c] && !r.cntrl[c] && !r.blank[c])) return SYMBOL
    // Not assigned yet anywhere: a later release may make it a letter.
    return newest.graph[c] || newest.print[c] || newest.cntrl[c] ? OTHER : MAYBE
  }
  return noSpace ? MAYBE : UNKNOWN
}

// With REG_ICASE glibc looks at the uppercase character, so both must agree. Where the two have
// different lengths its offset bookkeeping is involved as well: leave those alone.
const category = Array.from({ length: END }, (_, c) => (c < 0x80 ? UNKNOWN : own(c)))
const folded = category.map((k, c) => {
  if (c < 0x80) return k
  const ups = new Set(releases.map(r => r.up.get(c) ?? c))
  if ([...ups].some(u => width(u) !== width(c))) return UNKNOWN
  return [...ups].every(u => category[u] === k) ? k : k === UNKNOWN ? UNKNOWN : MAYBE
})

const blocks = []
const index = new Map()
function stage(table) {
  let first = ''
  for (let b = 0; b < END; b += 256) {
    const block = table.slice(b, b + 256).join('')
    if (!index.has(block)) { index.set(block, blocks.length); blocks.push(block) }
    if (b < 0x20000) first += index.get(block).toString(16).padStart(2, '0')
    else if (b === 0x20000) continue
  }
  return first
}
// Only the first two planes get a table: above them everything is "maybe" except the ideographs,
// and those are rare enough in source code to leave to git as well.
const plain = category.slice(0, 0x20000)
const fold = folded.slice(0, 0x20000)
const pad = Array(END - 0x20000).fill(MAYBE)
const ids = [stage(plain.concat(pad)), stage(fold.concat(pad))]
if (blocks.length > 256) throw new Error('too many blocks')
const list = hex => hex.match(/../g).map(h => parseInt(h, 16)).join(', ').replace(/((?:\d+, ){32})/g, '$1\n    ').replace(/ +\n/g, '\n')
const count = k => category.filter((x, c) => c >= 0x80 && x === k).length
console.error({ blocks: blocks.length, letters: count(LETTER), symbols: count(SYMBOL), spaces: count(SPACE), other: count(OTHER), unknown: count(UNKNOWN) })

writeFileSync(new URL('../src/regex_ctype.blood', import.meta.url), `/// What every glibc from ${versions[0]} to ${versions.at(-1)} agrees on about each non-ASCII character.
/// Written by tools/regex_ctype.mjs: do not edit.
namespace pickaxe

/// Releases disagree about more than letters.
priv const RX_CP_UNKNOWN: u8 = '0'
/// iswalpha, iswalnum, iswgraph and iswprint; not space, punct, cntrl or blank.
priv const RX_CP_LETTER: u8 = '1'
/// iswpunct, iswgraph and iswprint; not alnum, space, cntrl or blank.
priv const RX_CP_SYMBOL: u8 = '2'
/// iswspace, not iswalnum.
priv const RX_CP_SPACE: u8 = '3'
/// Neither iswalnum nor iswspace.
priv const RX_CP_OTHER: u8 = '4'
/// Not iswspace; iswalnum depends on the release.
priv const RX_CP_MAYBE: u8 = '5'

/// The category of a character. With \`icase\` it also holds for its uppercase form.
@inline
@overflow(wrap)
priv fn rx_cp_category(cp: u32, icase: bool) -> u8 {
    if cp >= 0x20000 { return RX_CP_MAYBE }
    let page = (cp >> 8).to_u64()
    let block = if icase { RX_CP_PAGES_FOLD[page] } else { RX_CP_PAGES[page] }
    RX_CP_BLOCKS[block.to_u64()][(cp & 255).to_u64()]
}

priv const RX_CP_PAGES: [u8; 512] = [
    ${list(ids[0])}
]

priv const RX_CP_PAGES_FOLD: [u8; 512] = [
    ${list(ids[1])}
]

priv const RX_CP_BLOCKS: [[u8; 256]; ${blocks.length}] = [
${blocks.map(b => `    b"${b}",`).join('\n')}
]
`)
