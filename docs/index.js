'use strict'
const $ = (id) => document.getElementById(id)
const names = Object.keys(catalog)
const groups = {
  all: ['All', '全部'],
  ai: ['AI & models', 'AI 与模型'],
  dev: ['Developer tools', '开发工具'],
  privacy: ['Privacy', '隐私处理'],
  media: ['Audio & subtitles', '音频与字幕'],
  data: ['Data & i18n', '数据与翻译'],
}
let group = 'all',
  slide = 0
const url = new URL(location.href)
let chinese =
  url.searchParams.get('lang') === 'zh' ||
  (!url.searchParams.has('lang') && navigator.language.startsWith('zh'))
const t = (en, zh) => (chinese ? zh : en)
const repo = (id) => 'https://github.com/anlan666/' + id
const offline = document.documentElement.hasAttribute('data-offline')
function demo(id) {
  const live = 'https://anlan666.github.io/' + id + '/'
  if (!Object.hasOwn(catalog, id)) return live
  return (offline ? 'tools/' + id + '.html' : live) + '?lang=' + t('en', 'zh')
}
function download(id) {
  if (offline) return ''
  return `<a href="downloads/v1.0.0/${id}.html" download="${id}.html">${t('↓ HTML', '↓ 离线版')}</a>`
}
const source = (id) => repo(id) + '/blob/main/README.zh-CN.md'
function art(id) {
  const rect = (x, y, w, h, fill, r = 3) =>
    `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}"/>`
  const label = (x, y, s, c, size = 14) =>
    `<text x="${x}" y="${y}" fill="${c}" font-family="monospace" font-size="${size}">${s}</text>`
  const loop = (n, f) => Array.from({ length: n }, (_, i) => f(i)).join('')
  let body = ''
  switch (id) {
    case 'turnfilm':
      body = ['#b6f964', '#6fe1cf', '#ffbb72', '#aad2ff', '#f58cba']
        .map((c, i) => {
          const bars = [
            [
              [6, 18],
              [73, 31],
              [143, 18],
              [215, 53],
              [350, 20],
            ],
            [
              [20, 46],
              [84, 24],
              [128, 15],
              [189, 44],
              [315, 16],
            ],
            [
              [58, 31],
              [117, 36],
              [205, 39],
              [295, 19],
            ],
            [
              [26, 17],
              [97, 24],
              [172, 16],
              [269, 22],
            ],
            [
              [154, 73],
              [295, 57],
            ],
          ][i]
          return (
            rect(0, 6 + 20 * i, 380, 11, '#253e40') +
            bars.map(([x, w]) => rect(x, 6 + 20 * i, w, 11, c)).join('')
          )
        })
        .join('')
      break
    case 'mask-repeat':
      body = loop(3, (i) => {
        const x = 6 + 125 * i
        return (
          rect(x, 7, 113, 86, '#fff', 7) +
          rect(x, 7, 23, 86, '#20202d', 4) +
          rect(x + 65, 15, 41, 9, '#121220', 1) +
          rect(x + 29, 33, 36, 5, '#a098cc') +
          loop(8, (k) => {
            const h = 10 + ((k * 7 + i * 5) % 30)
            return rect(x + 30 + 9 * k, 83 - h, 6, h, '#8262e8', 1)
          })
        )
      })
      break
    case 'sse-tape':
      body =
        label(5, 24, 'data: {"delta":"Hello"}', '#ffb3a6', 17) +
        loop(24, (i) => rect(5 + 15.5 * i, 39, 12, 22, i > 13 ? '#5b4e66' : '#fd805f', 2)) +
        rect(219, 32, 2, 38, '#fff') +
        label(5, 88, '14 / 24   DISCONNECTED', '#f5e9dc', 15)
      break
    case 'pausecut-edl':
      body =
        loop(184, (i) => {
          const muted = (i > 34 && i < 51) || (i > 102 && i < 125) || (i > 153 && i < 166)
          const h = muted ? 2 : 5 + 69 * Math.abs(Math.sin(i * 0.65) * Math.cos(i * 0.08))
          return rect(i * 2 + 6, 50 - h / 2, 1.6, h, '#ffce4a', 0)
        }) +
        [
          [76, 32],
          [212, 44],
          [314, 24],
        ]
          .map(([x, w]) => rect(x, 9, w, 82, '#ff79674a', 1))
          .join('')
      break
    case 'mcp-schemadiff':
      body =
        rect(6, 10, 366, 35, '#fce2e4') +
        rect(6, 55, 366, 35, '#dfefe9') +
        label(22, 33, '−  maximum: 100', '#9f3046', 17) +
        label(22, 78, '+  maximum: 50', '#1c6954', 17) +
        label(263, 49, 'breaking', '#3a275b', 15)
      break
    case 'har-postcard':
      body = loop(7, (i) => {
        const x = 25 + 35 * i
        return (
          label(0, 12 + i * 13, 'H' + (1 + (i % 3)), '#516a60', 11) +
          rect(x, 4 + i * 13, 12, 8, '#4587e0') +
          rect(x + 12, 4 + i * 13, i === 3 ? 139 : 32, 8, '#eb8058') +
          rect(x + (i === 3 ? 151 : 44), 4 + i * 13, 24 + i * 5, 8, '#008775')
        )
      })
      break
    case 'lora-shapecheck':
      body = loop(32, (i) => {
        const x = 4 + (i % 8) * 47,
          y = 5 + Math.floor(i / 8) * 23,
          bad = [4, 13, 19, 26].includes(i)
        return (
          rect(x, y, 42, 19, bad ? '#934f44' : '#244b48') +
          label(x + 9, y + 14, bad ? '×' : i >= 16 ? 'r16' : 'r8', bad ? '#fbe6cd' : '#b7f5d8', 12)
        )
      })
      break
    case 'subpin':
      body =
        rect(11, 74, 356, 1, '#b79073') +
        '<path d="M15 64 L161 15 L365 58" fill="none" stroke="#a34024" stroke-width="3"/>' +
        [
          [15, 64],
          [161, 15],
          [365, 58],
        ]
          .map(([x, y]) => rect(x - 6, y - 6, 12, 12, '#a34024', 6))
          .join('') +
        label(174, 20, '+1.60 s', '#7d371f') +
        label(13, 92, '01 s', '#7d371f', 12) +
        label(326, 92, '37 s', '#7d371f', 12)
      break
    case 'rowpair':
      body = [
        '001   P2   packed    →   shipped',
        '002   B1   2         →   5',
        '005   K1   2 rows    ?   1 row',
      ]
        .map(
          (s, i) =>
            rect(5, i * 30 + 6, 370, 26, i === 2 ? '#f9deda' : '#dfeafd') +
            label(16, i * 30 + 24, s, i === 2 ? '#8e3823' : '#234572', 15),
        )
        .join('')
      break
    case 'locale-stencil':
      body =
        label(8, 22, 'EN   Hello {{user.name}}', '#214b44', 18) +
        label(8, 52, 'ZH   你好 {{name}}', '#ad3928', 18) +
        rect(61, 58, 136, 2, '#ce4835') +
        label(8, 86, 'FIX  你好 {{user.name}}', '#137360', 18)
      break
  }
  return `<div class="art"><svg viewBox="0 0 380 100" xmlns="http://www.w3.org/2000/svg" aria-hidden="true" xml:space="preserve">${body}</svg></div>`
}
function spotlight() {
  const slug = ['turnfilm', 'sse-tape', 'pausecut-edl', 'lora-shapecheck'][slide]
  const c = catalog[slug]
  $('spot').style.background = c.background
  $('spot').innerHTML =
    `<div class="spot-nav"><span>${t('TRY AN EXAMPLE', '试一个例子')}　0${slide + 1} / 04</span><div class="arrows"><button id="prev" aria-label="${t('Previous example', '上一个示例')}">←</button><button id="next" aria-label="${t('Next example', '下一个示例')}">→</button></div></div><h2><a href="${demo(slug)}">${c.name} ↗</a></h2>${art(slug)}<p>${t(c.tip, c.zhTip)}</p>`
  for (const [id, dir] of [
    ['prev', 3],
    ['next', 1],
  ])
    $(id).onclick = () => {
      slide = (slide + dir) % 4
      spotlight()
      $(id).focus({ preventScroll: true })
    }
}
function refresh() {
  const q = $('search').value.trim().toLowerCase().split(/\s+/)
  const selected = names.filter((slug) => {
    const c = catalog[slug],
      s = (slug + ' ' + Object.values(c).join(' ')).toLowerCase()
    return (group === 'all' || group === c.group) && q.every((x) => s.includes(x))
  })
  $('label').textContent = group === 'all' ? t('All tools', '全部工具') : t(...groups[group])
  $('number').textContent = selected.length + ' / ' + names.length
  $('cards').innerHTML =
    selected
      .map((id) => {
        const x = catalog[id]
        return `<article>
    <a class="cover" style="background:${x.background};color:${x.foreground}" href="${demo(id)}"><span class="item-name">${x.name}</span><span class="index">${String(names.indexOf(id) + 1).padStart(2, '0')}</span>${art(id)}</a>
    <div class="inner"><div class="tag">${x.tag}</div><h3>${t(x.title, x.zhTitle)}</h3>
    <p>${t(x.text, x.zhText)}</p><div class="actions"><a href="${demo(id)}">${t('Try it', '打开工具')} ↗</a><a href="${repo(id)}">GitHub</a><a href="${source(id)}">中文指南</a>${download(id)}</div></div>
   </article>`
      })
      .join('') ||
    `<p>${t('No tools match. Clear the search or try All.', '没有匹配项。可清空搜索词或选择全部分类。')}</p>`
  document
    .querySelectorAll('[data-group]')
    .forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.group === group)))
}
function render() {
  document.documentElement.lang = chinese ? 'zh-CN' : 'en'
  $('lang').textContent = t('中文', 'English')
  $('previous').textContent = $('earlier').textContent = t('Earlier work', '以往作品')
  $('all').textContent = t('All repositories ↗', '全部仓库 ↗')
  $('eyebrow').textContent = t('Open source · 10 tools', '十款开源工具')
  $('title').innerHTML = t(
    'Small tools for<br>files you keep local.',
    '文件留在本机，<br>打开就能用。',
  )
  if (!offline) $('kit').textContent = t('↓ All 10 tools · ZIP', '↓ 下载全部 10 款工具 · ZIP')
  $('lead').textContent = offline
    ? t(
        'Open any of the ten tools offline. GitHub, guides and earlier projects need a connection.',
        '十款工具都可以断网运行。GitHub、使用指南和以往作品仍需联网访问。',
      )
    : t(
        'Use the built-in examples or download a copy. Unzip and open index.html in a browser. No account or installation required.',
        '每款工具都有内置样例。也可以一次下载，解压后打开 index.html 离线使用，无需注册或安装。',
      )
  $('foot').textContent = t(
    'Ten MIT-licensed tools by anlan666. Earlier projects have their own terms.',
    '这十款工具采用 MIT 许可。以往作品请查看各自仓库的说明。',
  )
  $('suggest').textContent = t('Report a broken link ↗', '反馈失效链接 ↗')
  $('search').placeholder = t('Search tools', '搜索工具')
  $('search').setAttribute('aria-label', $('search').placeholder)
  $('filters').innerHTML = Object.entries(groups)
    .map(([k, words]) => `<button data-group="${k}">${t(...words)}</button>`)
    .join('')
  $('archive').innerHTML = earlier
    .map(
      ([slug, name, en, zh, group, live]) =>
        `<div><a href="${repo(slug)}">${name}</a>${live ? `<a href="${demo(slug)}">${t('Open', '查看')} ↗</a>` : ''}<p>${t(en, zh)}</p></div>`,
    )
    .join('')
  spotlight()
  refresh()
}
$('filters').onclick = (e) => {
  if (e.target.dataset.group) {
    group = e.target.dataset.group
    refresh()
  }
}
$('search').oninput = refresh
$('lang').onclick = () => {
  chinese = !chinese
  url.searchParams.set('lang', chinese ? 'zh' : 'en')
  if (location.protocol.startsWith('http')) history.replaceState(null, '', url)
  render()
}
document.addEventListener('keydown', (e) => {
  if (e.key === '/' && e.target !== $('search') && !e.metaKey && !e.ctrlKey) {
    e.preventDefault()
    $('search').focus()
  }
  if (e.key === 'Escape' && e.target === $('search')) {
    $('search').value = ''
    refresh()
  }
})
render()
