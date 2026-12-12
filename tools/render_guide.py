"""Generate the portable offline guide. Build dependency: markdown-it-py."""
import base64
import re
import tomllib
from pathlib import Path
from urllib.parse import quote
from markdown_it import MarkdownIt

root = Path(__file__).resolve().parents[1]
src = (root / "HANDOFF.md").read_text(encoding="utf8")
version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf8"))["project"]["version"]
md = MarkdownIt().enable("table")
body = md.render(src)
body = re.sub(r'<p>接入已有图库.*?</p>',
              '<p>接入已有图库？本页第 8 节附有完整的 <a href="#step8">Image Store 存储规范</a>。</p>',
              body, count=1)
body = body.replace('href="IMAGE_STORE.md"', 'href="#step8"')
# Keep the two source documents independent on GitHub and portable as one page offline.
spec = md.render((root / "IMAGE_STORE.md").read_text(encoding="utf8"))
spec = spec.replace('href="HANDOFF.md"', 'href="#step1"')
for slug, section in (("只补来源怎么交", 5), ("批量处理怎么跑", 6)):
    spec = spec.replace(f'href="HANDOFF.md#{quote(slug)}"', f'href="#step{section}"')
spec = spec.replace('href="src/data_process/shards.py"',
                    'href="https://github.com/hezi-ywt/data-process/blob/main/src/data_process/shards.py"')
spec = re.sub(r'<(/?)h([123])>', lambda m: f'<{m[1]}h{int(m[2]) + 1}>', spec)
toc = []
for pos, title in enumerate(re.findall(r"<h3>(.*?)</h3>", spec), 1):
    spec = spec.replace(f"<h3>{title}</h3>", f'<h3 id="store-{pos}">{title}</h3>', 1)
    toc.append(f'<a href="#store-{pos}">{title}</a>')
spec = spec.replace('<h3 id="store-1">', '<div class="contents">' + "".join(toc)
                    + '</div><h3 id="store-1">', 1)
spec = re.sub(r'<pre><code class="language-text">([^<]*)</code></pre>\s*<p>(<strong>图 [1-4].*?)</p>',
              r'<figure class="storage"><pre><code>\1</code></pre><figcaption>\2</figcaption></figure>',
              spec, flags=re.S)
body += '<article class="spec">' + spec + '</article>'
body = body.replace(f'<a href="https://github.com/hezi-ywt/data-process/releases/download/v{version}/HANDOFF.html">下载离线填表页</a>',
                    f'<a href="#step2">去填人工清单</a>')
nav = []
names = ["选交付方式", "人工整理", "同图多来源", "已有索引", "只补来源", "批量处理", "验收与回执", "存储规范"]
for i, heading in enumerate(re.findall(r"<h2>(.*?)</h2>", body), 1):
    anchor = f"step{i}"
    slug = re.sub(r"[^\w-]", "", heading)
    body = body.replace(f'href="#{quote(slug)}"', f'href="#{anchor}"')
    body = body.replace(f"<h2>{heading}</h2>", f'<h2 id="{anchor}"><span>{i:02}</span>{heading}</h2>', 1)
    nav.append(f'<a href="#{anchor}"><small>{i:02}</small>{names[i-1]}</a>')
assert len(nav) == len(names)
assert all(f'href="#step{i}"' in body for i in (2, 4, 5, 6))
body = re.sub(r"　·　\d{4}-\d{2}-\d{2}</p>", "</p>", body, count=1)
body = body.replace('<table>', '<div class="table"><table>').replace('</table>', '</table></div>')

# Short diagrams reflow without shrinking text on phones.
plots = [
    '''<div class="relations">
    <div><b>山谷 / 01.png</b><div><span>Pixiv　00801 · 第 1 页</span><span>Danbooru　520 · 单图</span></div></div>
    <div><b>山谷 / 03.png</b><div><span>Pixiv　00801 · 第 3 页</span></div></div>
    <div><b>夜景.jpg</b><div><span class="pending">人工整理 · 原站待补</span></div></div>
    </div>''',
    '''<div class="branch"><b>核对图片编号和来源证据</b>
    <div class="choices"><div><strong>图已存在</strong>追加新来源</div>
    <div><strong>来源也存在</strong>跳过重复记录</div>
    <div class="pending"><strong>未命中或有冲突</strong>回查原件或索引</div></div></div>''',
    '''<div class="flow"><span><b>核原件</b>路径和 MD5</span><i>→</i>
    <span><b>转 WebP</b>算 SHA-256</span><i>→</i><span><b>写分片</b>保留每条来源</span>
    <i>→</i><span><b>校验交付包</b>出校验单</span></div>''',
]
for diagram in plots:
    body, matches = re.subn(r'<pre><code class="language-text">(?:山谷/01|接收方核对|原件 \+ 来源).*?</code></pre>\s*<p>(<strong>图 [123].*?)</p>',
                            r'<figure>' + diagram + r'<figcaption>\1</figcaption></figure>', body, count=1, flags=re.S)
    assert matches == 1
panel = '''
<section class="kit" aria-label="人工整理工具">
  <div><b>帮我填好图片路径</b>
  <p>只在手工整理时使用。选中 images 文件夹，网页会列出相对路径。图片留在本机，生成清单时无需联网。</p></div>
  <div class="actions">
  <button type="button" id="select">选择 images 文件夹</button>
  <input hidden type="file" id="folder" multiple webkitdirectory>
  <a href="templates/sources.csv">空白清单</a>
  <a href="templates/links.csv">补来源表</a>
  <a href="templates/delivery.txt">交接说明</a>
  </div>
  <div id="feedback" role="status" aria-live="polite"></div>
  <a id="save" download="sources.csv" hidden>下载生成的 sources.csv</a>
</section>
'''
end_steps = body.index('</ol>', body.index('<h2 id="step2">')) + len('</ol>')
body = body[:end_steps] + panel + body[end_steps:]
def inline_file(m):
    path = root / m[1]
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    mime = "text/csv" if path.suffix == ".csv" else "text/plain"
    name = ("example-" if path.parent.name == "examples" else "") + path.name
    return f'<a download="{name}" href="data:{mime};charset=utf-8;base64,{data}">'
body = re.sub(r'<a href="((?:templates|examples)/[^"]+)">', inline_file, body)
css = '''
:root{color-scheme:light dark;--paper:#fffefa;--ink:#1c302d;--sub:#4c6360;--line:#d5dfd9;--brand:#096454;--soft:#e9f4ef;--bg:#f2f5f1;--blue:#205782;--tint:#eaf2f8;--rust:#945015;--sand:#fff1dc;--button:#096454}
@media(prefers-color-scheme:dark){:root{--paper:#101918;--ink:#ebf5ef;--sub:#b7c8c4;--line:#334943;--brand:#79dbc3;--soft:#183c35;--bg:#1a2826;--blue:#a0ccff;--tint:#1d3448;--rust:#ffd295;--sand:#453220;--button:#166b5d}}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.8 "Microsoft YaHei UI","PingFang SC",sans-serif}
.wrap{display:grid;grid-template-columns:182px minmax(0,778px);gap:66px;max-width:1110px;margin:auto;padding:0 36px}
aside{position:sticky;top:48px;align-self:start}
aside header{font-weight:700;color:var(--brand);letter-spacing:.04em;font-size:14px;border-bottom:1px solid var(--line);padding-bottom:18px;margin-bottom:14px}
nav a{display:flex;align-items:center;gap:16px;font-size:14px;line-height:2.8;text-decoration:none;color:var(--sub)}
nav small,h2 span,.version{font:13px Consolas,monospace}
nav a.current,nav a:hover{font-weight:700;color:var(--brand)}
main{padding:48px 0 80px;min-width:0;overflow-wrap:anywhere}
.kicker{color:var(--brand);font-size:13px;letter-spacing:.1em;display:flex;align-items:center;gap:12px;font-weight:700}
.kicker:before{content:"";border-top:3px solid;width:28px}
h1,h2,h3{line-height:1.46;letter-spacing:-.02em}
h1{font-size:36px;margin:15px 0}
h2{display:flex;align-items:baseline;gap:14px;font-size:25px;margin:44px 0 18px;padding-top:30px;border-top:1px solid var(--line)}
h2 span{color:var(--brand);font-size:16px}
h3{font-size:20px;margin:26px 0 12px}
p{margin:13px 0}h1+p{font-size:18px}h1+p+p{font-size:14px;color:var(--sub)}
blockquote{margin:16px 0;border-left:3px solid var(--brand);padding:14px 20px;background:var(--soft);font-size:15px;border-radius:0 7px 7px 0}
blockquote p{margin:0}
blockquote button{margin-top:10px;padding:6px 13px;font-size:13px}
strong,h3{color:var(--brand)}
a{color:var(--blue);text-underline-offset:4px}a:hover{text-decoration-thickness:2px}
.kit{padding:21px 24px;border-radius:10px;background:var(--soft);margin:26px 0 0}
.kit b{font-size:18px}.kit p{font-size:14px;color:var(--sub);margin:4px 0 14px}
.actions{display:flex;gap:14px 22px;align-items:center;flex-wrap:wrap}
.actions a{font-size:14px}
button{border:0;border-radius:6px;background:var(--button);color:#fff;font-family:inherit;font-size:14px;font-weight:600;padding:11px 16px;cursor:pointer}
button:hover{filter:brightness(1.1)}
#feedback:not(:empty){margin:15px 0 6px;color:var(--sub);font-size:14px}#save{font-weight:700}
.table{margin:20px 0;max-width:100%;overflow:auto}
table{width:100%;font-size:15px;border-collapse:collapse;line-height:1.65}
th,td{padding:12px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{background:var(--bg);color:var(--sub);font-size:14px}
td:first-child{min-width:10em;font-weight:600}
#step1+.table td:first-child{width:35%}
td:first-child code{background:none;color:var(--blue);padding:0}
td:empty:after{content:"—";color:var(--sub)}
code,pre{font: .92em/1.65 Consolas,"Microsoft YaHei",monospace}
code{background:var(--bg);padding:2px 5px;border-radius:4px}
pre{padding:16px 20px;background:var(--bg);border-radius:8px;white-space:pre-wrap}
pre code{font-size:1em;padding:0}
figure{margin:26px 0 22px}
figure>div{border:1px solid var(--line);border-radius:10px;padding:24px;font-size:15px}
figcaption{font-size:14px;color:var(--sub);margin:12px 0}
.relations{display:grid;gap:12px}
.relations>div{display:grid;grid-template-columns:37% 1fr;align-items:center;gap:42px}
.relations b,.relations span,.branch b,.choices div,.flow span{display:block;text-align:center;padding:9px 7px;border-radius:6px}
.relations b,.branch b,.flow span{background:var(--soft);color:var(--brand)}
.relations b,.relations span{position:relative}
.relations b:after,.relations span:before{content:"";position:absolute;top:50%;border-top:1px solid var(--sub);width:21px}
.relations b:after{left:100%}.relations span:before{right:100%}
.relations span,.choices div{background:var(--tint);color:var(--blue)}
.relations>div>div{display:grid;gap:6px;position:relative}
.relations>div:first-child>div:before{content:"";position:absolute;top:calc(25% - 1.5px);bottom:calc(25% - 1.5px);left:-21px;border-left:1px solid var(--sub)}
figure .pending{color:var(--rust);background:var(--sand)}
.branch b{max-width:320px;margin:auto}
.choices{display:grid;grid-template-columns:1fr 1fr 1fr;gap:15px;margin-top:36px;position:relative}
.choices:before{content:"";position:absolute;left:calc(16.6667% - 5px);right:calc(16.6667% - 5px);top:-18px;border-top:1px solid var(--sub)}
.choices div{position:relative}.choices strong{display:block;color:inherit}
.choices div:before{content:"";position:absolute;bottom:100%;left:50%;height:18px;border-left:1px solid var(--sub)}
.choices div:nth-child(2):before{height:36px}
.flow{display:flex;align-items:center;gap:10px}
.flow span{flex:1}.flow b{display:block}.flow i{font-style:normal;color:var(--sub)}
.contents{display:grid;grid-template-columns:1fr 1fr;gap:8px 20px;background:var(--soft);border-radius:8px;padding:16px 20px;font-size:15px}
.spec h3{margin-top:40px;border-top:1px solid var(--line);padding-top:24px}
.spec h4{font-size:17px;line-height:1.6;margin:26px 0 10px}
.spec h4 code{color:var(--sub);font-size:14px}
.spec h4+div.table{margin-top:8px}
.spec table{table-layout:fixed;width:100%}
.spec td:first-child{min-width:0}
.spec table:has(th:nth-child(3)) th:first-child{width:32%}
.spec table:has(th:nth-child(3)) th:nth-child(2){width:23%}
.spec table:not(:has(th:nth-child(3))) th:first-child{width:36%}
.spec td code{padding:0;background:none}
.spec pre{tab-size:4}
.storage pre{border-left:3px solid var(--brand);background:var(--soft)}
.storage pre code{background:transparent}
.spec pre:has(.language-python){white-space:pre-wrap;word-break:normal}
.spec h4{overflow-wrap:anywhere}
ol{padding-left:1.35em}li{margin:10px 0}
@media(max-width:1000px){.wrap{display:block;max-width:845px;padding:0 26px}aside{display:none}main{padding-top:28px}}
@media(max-width:620px){
.wrap{padding:0 18px}main{padding:24px 0 48px}body,h1+p{font-size:16px}
h1{font-size:28px}h2{font-size:21px;gap:10px;margin:34px 0 14px;padding-top:25px}h3{font-size:18px}
.kit{padding:17px}.actions{gap:12px 17px}button{width:100%}
th,td{font-size:14px;padding:10px 7px}td:first-child{min-width:6.2em}blockquote{font-size:14px;padding:12px 14px}
.table:has(th:nth-child(5)) :is(th,td){padding:7px 3px;font-size:13px}
.table:has(th:nth-child(5)) :is(th,td):first-child{width:31%;min-width:0}
.table:has(th:nth-child(5)) table{table-layout:fixed}
.table:has(th:nth-child(5)) th:nth-child(2){width:23%}
.table:has(th:nth-child(5)) th:nth-child(3){width:18%}
.table:has(th:nth-child(5)) th:nth-child(4){width:12%}
pre{font-size:13px;padding:13px 11px}
.contents{grid-template-columns:1fr;font-size:14px}
.spec th,.spec td{font-size:13px;padding:10px 5px}
.spec h4{font-size:16px}.spec h4 code{display:block;margin-top:5px}
.spec pre{font-size:12px;line-height:1.75}
.spec table:has(th:nth-child(3)) th:first-child{width:35%}
.spec table:has(th:nth-child(3)) th:nth-child(2){width:25%}
.spec table:not(:has(th:nth-child(3))) thead,.spec h4+.table:has(th:nth-child(3)) thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.spec table:not(:has(th:nth-child(3))) :is(tbody,tr,td),.spec h4+.table:has(th:nth-child(3)) :is(tbody,tr,td){display:block;border:0;padding:0}
.spec table:not(:has(th:nth-child(3))) tr,.spec h4+.table:has(th:nth-child(3)) tr{border-top:1px solid var(--line);padding:11px 0 12px}
.spec table:not(:has(th:nth-child(3))) td,.spec h4+.table:has(th:nth-child(3)) td{font-size:14px}
.spec h4+.table:has(th:nth-child(3)) tr{display:grid;grid-template-columns:minmax(0,1fr) auto;row-gap:4px;column-gap:12px}
.spec h4+.table:has(th:nth-child(3)) td:last-child{grid-column:1/-1}
.spec h4+.table:has(th:nth-child(3)) td:nth-child(2){color:var(--brand)}
.spec table:not(:has(th:nth-child(3))) td:first-child{margin-bottom:5px;color:var(--brand)}
.spec table:not(:has(th:nth-child(3))) td:first-child code{display:inline-block}
.spec h4+div.table{margin-top:14px}
figure>div{padding:14px 10px;font-size:14px}
.relations>div{gap:24px;grid-template-columns:36% 1fr}
.relations b,.relations span{padding:8px 3px;font-size:13px}
.relations span:before,.relations b:after{width:12px}
.relations>div:first-child>div:before{left:-12px}
.choices{grid-template-columns:1fr;gap:9px;margin:14px 0 0 23px}
.choices:before{top:-14px;left:-13px;bottom:23px;border-left:1px solid var(--sub);border-top:0}
.choices div:before,.choices div:nth-child(2):before{top:50%;bottom:auto;left:-13px;border-top:1px solid var(--sub);height:0;width:13px}
.choices strong{display:inline;margin-right:9px}
.flow{flex-direction:column;gap:3px}.flow span{width:100%}.flow b{display:inline;margin-right:12px}.flow i{transform:rotate(90deg);line-height:1.2}
}
@media print{.wrap{display:block;max-width:none;padding:0}aside,.kit,button{display:none}main{padding:0}body,h1+p{font-size:11pt}figure,tr,pre{break-inside:avoid}h2,h3{break-after:avoid}*{print-color-adjust:exact}}
'''
script = r'''
const headings = Array.from(document.querySelectorAll('h2'));
const nav = Array.from(document.querySelectorAll('nav a'));
function highlight() {
  let current = headings.findLastIndex(h=>h.getBoundingClientRect().top < innerHeight*.35);
  if (scrollY+innerHeight >= document.body.scrollHeight-2) current = headings.length-1;
  nav.forEach((a,i)=>a.classList.toggle('current',i===Math.max(0,current)));
}
addEventListener('scroll',highlight,{passive:true});highlight();
document.querySelectorAll('blockquote').forEach((box,i)=>{
  const button=document.createElement('button'), message=box.querySelector('p');
  const label=['复制交接示例','复制索引说明','复制回执模板'][i];
  button.type='button';
  button.textContent=label;
  button.onclick=async()=>{
    try {
      await navigator.clipboard.writeText(message.innerText);
      button.textContent='已复制';
    } catch {
      const range=document.createRange(), selection=getSelection();
      range.selectNodeContents(message);
      selection.removeAllRanges();selection.addRange(range);
      button.textContent='已选中，请手动复制';
    }
    setTimeout(()=>{button.textContent=label},3000);
  };
  box.append(button);
});
const folder=document.querySelector('#folder'), save=document.querySelector('#save'), feedback=document.querySelector('#feedback');
document.querySelector('#select').onclick=()=>{folder.value='';folder.click()};
folder.onchange=()=>{
  if(save.hasAttribute('href')) URL.revokeObjectURL(save.href);
  save.removeAttribute('href'); save.hidden=true;
  const paths=Array.from(folder.files,f=>f.webkitRelativePath);
  const invalid=paths.find(p=>!p.startsWith('images/') || !/\.(png|jpe?g|webp|avif|gif|bmp|tiff?)$/i.test(p) || /[\t\r\n\\:]/.test(p));
  if (!paths.length || invalid || invalid==='') {
    feedback.textContent='请选名为 images 的目录，里面只放图片和子目录。'+(invalid?'请检查 '+invalid:'');return;
  }
  const lines=paths.sort().map(p=>'"'+p.replaceAll('"','""')+'",manual,,,,,,');
  const csv='\uFEFFpath,origin,post_id,seq,page_count,uri,orig_md5,note\r\n'+lines.join('\r\n')+'\r\n';
  save.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  feedback.textContent='已列出 '+paths.length+' 个文件。请把清单放在 images 旁边，补全已知来源。此处不算哈希，也没有检查文件能否解码。';
  save.hidden=false;
};
'''
page = f"""<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>图片交接指南 · data-process v{version}</title><style>{css}</style></head>
<body><div class="wrap"><aside><header>图片数据交接</header><nav>{''.join(nav)}</nav></aside>
<main><div class="kicker">DATA PROCESS　 /　交接指南　v{version}</div>{body}</main></div>
<script>{script}</script></body></html>"""
(root / "HANDOFF.html").write_text(page, encoding="utf8", newline="\n")
