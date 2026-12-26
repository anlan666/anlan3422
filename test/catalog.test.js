'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const file = (name) => fs.readFileSync(name, 'utf8')
const { catalog, earlier } = vm.runInNewContext(
  file('docs/projects.js') + '\n;({catalog,earlier})',
  {},
  { timeout: 1000 },
)
const readme = file('README.md')
test('all tools have a distinct slug, bilingual descriptions and working index paths', () => {
  const ids = Object.keys(catalog)
  assert.equal(ids.length, 10)
  for (const id of ids) {
    const tool = catalog[id]
    assert.match(id, /^[a-z0-9-]+$/)
    assert.ok(tool.title && tool.text && tool.tip && tool.zhTitle && tool.zhText && tool.zhTip)
    assert.ok(readme.includes('https://anlan666.github.io/' + id + '/'))
    assert.ok(readme.includes('https://github.com/anlan666/' + id + '/blob/main/README.zh-CN.md'))
    assert.match(tool.background, /^#[0-9a-f]{6}$/i)
    assert.ok(file('docs/index.js').includes("case '" + id + "'"))
  }
})
test('previous projects stay separate', () => {
  for (const [id, name, en, zh, group, live] of earlier) {
    assert.ok(!catalog[id])
    assert.ok(name && en && zh && group)
    assert.ok(readme.includes('https://github.com/anlan666/' + id + ')'))
    if (live) assert.ok(readme.includes('https://anlan666.github.io/' + id + '/'))
  }
})
test('local assets are present', () => {
  for (const [, path] of file('docs/index.html').matchAll(/(?:href|src)="([^"#:/]+)"/g)) {
    assert.equal(fs.statSync('docs/' + path).isFile(), true)
  }
})
