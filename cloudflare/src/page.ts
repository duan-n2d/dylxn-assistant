// Minimal single-page client for /ask. The token stays in this browser's localStorage.
export const PAGE = `<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dylxn Assistant</title>
<style>
body{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#222;background:#fafaf7}
textarea,input{width:100%;box-sizing:border-box;font:inherit;padding:.5rem;margin:.25rem 0 .75rem}
button{font:inherit;padding:.5rem 1rem}
pre{white-space:pre-wrap;background:#fff;border:1px solid #ddd;padding:1rem}
li{margin:.25rem 0}
</style></head><body>
<h1>Dylxn Assistant</h1>
<label>Token (nếu có)<input id="t" type="password" autocomplete="off"></label>
<label>Câu hỏi<textarea id="q" rows="3"></textarea></label>
<button id="b">Hỏi</button>
<pre id="a" hidden></pre><ul id="s"></ul>
<script>
const $=id=>document.getElementById(id);
try{$("t").value=localStorage.getItem("tok")||""}catch{}
$("b").onclick=async()=>{
  const a=$("a"),s=$("s");a.hidden=false;a.textContent="…";s.textContent="";
  try{localStorage.setItem("tok",$("t").value)}catch{}
  const r=await fetch("/ask",{method:"POST",headers:{"Content-Type":"application/json",...($("t").value?{Authorization:"Bearer "+$("t").value}:{})},body:JSON.stringify({question:$("q").value})});
  const d=await r.json();
  if(!r.ok){a.textContent=d.detail||("Lỗi "+r.status);return}
  a.textContent=d.answer;
  d.sources.forEach((x,i)=>{const li=document.createElement("li");li.textContent="["+(i+1)+"] "+x.title+(x.heading?" › "+x.heading:"")+" ("+x.source+")";s.appendChild(li)});
};
</script></body></html>`
