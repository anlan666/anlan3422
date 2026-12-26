'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { createHash } = require('node:crypto')
const files = require('../sources.json')
const read = (path) => fs.readFileSync(path, 'utf8')
const tools = vm.runInNewContext(
  read('docs/projects.js') + '\n;Object.keys(catalog)',
  {},
  { timeout: 1000 },
)
const sum = (data) => createHash('sha256').update(data).digest('hex')

test('one pinned source and one standalone download for every listed tool', () => {
  assert.deepEqual([...tools].sort(), Object.keys(files).sort())
  const folder = 'docs/downloads/v1.0.0/'
  assert.deepEqual(
    fs
      .readdirSync(folder)
      .filter((name) => !name.startsWith('.'))
      .sort(),
    [...tools].map((slug) => slug + '.html').sort(),
  )
  for (const slug of tools) {
    assert.match(files[slug], /^[0-9a-f]{40}$/)
    const doc = read(folder + slug + '.html')
    assert.ok(doc.includes('https://github.com/anlan666/' + slug + '"'))
    assert.ok(doc.includes('MIT License'))
    assert.doesNotMatch(doc, /<script src=|rel="stylesheet"/)
    for (const [, js] of doc.matchAll(/<script>([\s\S]*?)<\/script>/g)) new vm.Script(js)
  }
})
test('the advertised ZIP and ten individual HTML files have matching checksums', () => {
  const path = 'docs/downloads/'
  const names = new Set()
  for (const row of read(path + 'SHA256SUMS')
    .trim()
    .split('\n')) {
    const [digest, name] = row.split('  ')
    assert.match(name, /^(local-tools-v1\.0\.0\.zip|v1\.0\.0\/[a-z0-9-]+\.html)$/)
    assert.equal(sum(fs.readFileSync(path + name)), digest)
    names.add(name)
  }
  assert.equal(names.size, 11)
  assert.ok(read('docs/index.html').includes('href="downloads/local-tools-v1.0.0.zip"'))
})
test('online and offline links carry the language only to tools that support it', () => {
  const source = read('docs/index.js')
  const start = source.indexOf('const t =')
  const end = source.indexOf('function art(')
  assert.ok(start >= 0 && end > start)
  for (const chinese of [true, false])
    for (const offline of [true, false]) {
      const env = {
        chinese,
        document: { documentElement: { hasAttribute: (key) => key === 'data-offline' && offline } },
      }
      const { demo, download } = vm.runInNewContext(
        read('docs/projects.js') + '\n' + source.slice(start, end) + '\n;({demo,download})',
        env,
        { timeout: 1000 },
      )
      for (const id of tools) {
        const base = offline ? 'tools/' + id + '.html' : 'https://anlan666.github.io/' + id + '/'
        assert.equal(demo(id), base + '?lang=' + (chinese ? 'zh' : 'en'))
        if (offline) assert.equal(download(id), '')
        else assert.ok(download(id).includes('downloads/v1.0.0/' + id + '.html'))
      }
      assert.equal(demo('make-a-move'), 'https://anlan666.github.io/make-a-move/')
    }
})
