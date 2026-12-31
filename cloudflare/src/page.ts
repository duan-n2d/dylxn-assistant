export const PAGE = `<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dylxn Assistant</title>
<style>
:root{font:16px/1.5 system-ui,sans-serif;color-scheme:light;color:#1a2440;background:#f3f5fb}
body{max-width:48rem;margin:2rem auto;padding:0 1rem}header{display:flex;align-items:center;justify-content:space-between;gap:.75rem}h1{margin:.1rem 0;font-size:1.9rem}p{margin:.45rem 0 1rem}.card{background:white;border:1px solid #dce1eb;border-radius:14px;padding:1.15rem;margin:1rem 0}
label{display:block;font-weight:650}textarea,input,select{display:block;width:100%;box-sizing:border-box;font:inherit;padding:.6rem;border:1px solid #a0abc1;border-radius:8px;margin:.3rem 0 .8rem;background:white;color:#1a2440}
button{font:inherit;font-weight:650;padding:.55rem 1rem;border-radius:8px;border:1px solid #9aa8c0;background:white;color:#1a2440;cursor:pointer}
input[type=checkbox]{display:inline;width:auto;margin:0 .35rem .9rem 0}button.primary{background:#2448ae;color:white;border-color:#2448ae}button:disabled{cursor:wait;opacity:.6}[hidden]{display:none!important}.row{display:flex;gap:.55rem;flex-wrap:wrap}.muted{color:#4b566f;font-size:.92rem}.status{min-height:1.5rem}.answer{white-space:pre-wrap;overflow-wrap:anywhere}li{margin:.4rem 0}a{color:#2448ae}.source-details{overflow-wrap:anywhere}.source-details p{margin:.35rem 0 .65rem}.source-details summary{cursor:pointer}.example{margin:.4rem 0 .8rem} @media(max-width:480px){body{margin:1.1rem auto;padding:0 .75rem}.card{padding:.85rem}h1{font-size:1.55rem}button{min-height:44px}#ask,#unlock{width:100%}}
</style></head><body>
<header><div><h1>Dylxn Assistant</h1><p class="muted">Hỏi đáp từ kho tài liệu Dylxn</p></div><button id="out" type="button" hidden>Đăng xuất</button></header>
<section class="card" id="gate"><p id="status" class="status" role="status">Đang kiểm tra đăng nhập…</p><form id="login" hidden autocomplete="off">
<label for="pin">Mã PIN gồm 4 chữ số</label>
<input type="password" id="pin" inputmode="numeric" pattern="[0-9]{4}" maxlength="4" autocomplete="off" required>
<button id="unlock" class="primary" type="submit">Đăng nhập</button></form></section>
<main id="main" hidden>
<section class="card"><label for="model">Model trả lời</label><select id="model"></select>
<p class="muted" id="modelInfo"></p>
<details id="setup"><summary>Thêm model bằng API key</summary>
<p class="muted">Đặt tên để dễ chọn. Key chỉ giữ trong tab này và gửi đến nhà cung cấp bạn chọn khi hỏi. Hồ sơ dùng lâu dài có thể đặt trong Worker Secret.</p>
<form id="profile">
<label>Tên hiển thị<input id="alias" maxlength="60" required placeholder="Ví dụ: Gemini cá nhân"></label>
<label>Nhà cung cấp<select id="provider"><option value="gemini">Google Gemini</option><option value="openrouter">OpenRouter</option></select></label>
<label>Model ID<input id="modelName" maxlength="160" required placeholder="Model ID từ nhà cung cấp"></label>
<label>API key nhà cung cấp<input id="key" type="password" required maxlength="512" autocomplete="off"></label>
<button type="submit">Thêm vào danh sách</button>
</form></details>
<button id="remove" type="button" hidden>Xóa model đang chọn khỏi tab</button>
</section>
<form class="card" id="question">
<label>Câu hỏi<textarea id="q" rows="3" maxlength="2000" required placeholder="Ví dụ: Graph Engineer là gì?"></textarea></label>
<p class="muted">Có tài liệu về Graph, RAG và Data Modeling.<span id="webNotice" hidden> Nếu kho thiếu, app sẽ tìm thêm trong tài liệu kỹ thuật chính thức.</span></p>
<div class="example row" aria-label="Câu gợi ý">
<button data-question="Graph Engineer là gì?" type="button">Graph Engineer</button>
<button data-question="SCD Type 2 lưu lịch sử thế nào?" type="button">SCD Type 2</button>
<button data-question="Hybrid search trong RAG là gì?" type="button">Hybrid search</button>
<button data-question="OLTP là gì?" type="button">OLTP</button>
</div><label id="graphOption" class="muted" hidden><input id="g" type="checkbox"> Thử tìm thêm qua quan hệ (GraphRAG)</label>
<button id="ask" class="primary" type="submit">Hỏi</button>
</form>
<section id="result" class="card" hidden aria-live="polite">
<div id="a" class="answer"></div><p id="by" class="muted"></p><div id="sourceBox" hidden><h2>Tài liệu tham khảo</h2><ol id="sources"></ol></div>
</section></main>
<script>
const $=id=>document.getElementById(id);
const state={saved:[],custom:new Map(),serial:0};
const providerName=p=>({cloudflare:"Cloudflare",gemini:"Google Gemini",openrouter:"OpenRouter"}[p]||p);
function updateInfo(){
  const id=$("model").value,p=state.custom.get(id)||state.saved.find(x=>x.id===id);
  $("remove").hidden=!state.custom.has(id);
  $("modelInfo").textContent=!p?"":p.provider==="cloudflare"
    ?"Model có sẵn, không cần API key."
    :providerName(p.provider)+" · "+p.model+". Nhà cung cấp nhận câu hỏi và đoạn nguồn liên quan; có thể tính phí theo key.";
}
function renderModels(selected){
  const s=$("model");s.replaceChildren();
  for(const p of [...state.saved,...state.custom.values()]) s.add(new Option(p.name,p.id));
  if(selected&&Array.from(s.options).some(o=>o.value===selected))s.value=selected;
  updateInfo();
}
async function api(path,body,onHeaders){
  const options={redirect:"error",cache:"no-store",mode:"same-origin",referrerPolicy:"same-origin"};
  if(body!==undefined)Object.assign(options,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const r=await fetch(path,options);
  if(onHeaders)onHeaders(r.headers);
  const d=await r.json().catch(()=>null);
  if(!r.ok||!d){
    const err=Error(d?.detail||("Không nhận được phản hồi hợp lệ ("+r.status+")."));
    err.httpStatus=r.status;err.result=d;throw err;
  }
  return d;
}
async function start(){
  try{
    const config=await api("/models");
    state.saved=config.models;
    $("graphOption").hidden=config.graphTrial!==true;
    $("webNotice").hidden=config.webDocs!==true;
    $("login").hidden=true;
    $("gate").hidden=true;$("main").hidden=false;$("out").hidden=false;
    renderModels("cloudflare");
  }catch(e){
    $("gate").hidden=false;$("main").hidden=true;$("out").hidden=true;
    $("login").hidden=e.httpStatus!==401;
    $("status").textContent=e.message;
  }
}
$("login").onsubmit=async e=>{
  e.preventDefault();
  if($("unlock").disabled)return;
  $("unlock").disabled=true;
  const pin=$("pin").value;
  $("pin").value="";
  $("status").textContent="Đang đăng nhập…";
  try{
    await api("/session",{pin});
    await start();
  }catch(e){
    $("status").textContent=e.message;
    if(e.httpStatus===403||e.httpStatus===503)$("login").hidden=true;
  }
  finally{$("unlock").disabled=false}
};
for(const btn of document.querySelectorAll("[data-question]")){
  btn.onclick=()=>{$("q").value=btn.dataset.question;$("q").focus()};
}
function renderAnswer(answer,list){
  const target=$("a");
  target.replaceChildren();
  let pos=0;
  for(const m of answer.matchAll(/\\[Source ([0-9]+)\\]/g)){
    target.append(document.createTextNode(answer.slice(pos,m.index)));
    const i=Number(m[1]);
    if(i>0&&i<=list.length){
      const a=document.createElement("a");
      a.href="#nguon-"+i;a.textContent="[Nguồn "+i+"]";
      a.onclick=()=>{const d=$("nguon-"+i);if(d)d.open=true};
      target.append(a);
    }else target.append(document.createTextNode("[Không xác minh được nguồn]"));
    pos=m.index+m[0].length;
  }
  target.append(document.createTextNode(answer.slice(pos)));
}
function renderSources(list){
  $("sourceBox").hidden=!list.length;
  $("sources").replaceChildren();
  list.forEach((x,i)=>{
    const li=document.createElement("li"),d=document.createElement("details"),label=document.createElement("summary"),text=document.createElement("p");
    d.className="source-details";d.id="nguon-"+(i+1);d.dataset.source=x.source;d.dataset.title=x.title;
    label.textContent=x.title+(x.heading?" › "+x.heading:"");
    text.textContent=x.excerpt||x.source;
    d.append(label,text);
    if(x.source.startsWith("https://")){
      const u=new URL(x.source);
      if(["kafka.apache.org","airflow.apache.org","docs.getdbt.com","duckdb.org","learn.microsoft.com"].includes(u.hostname)){
        const link=document.createElement("a");link.href=u.href;link.textContent="Mở tài liệu chính thức ↗";
        link.target="_blank";link.rel="noopener noreferrer";d.append(link);
      }
    }
    li.append(d);$("sources").append(li);
  });
}
$("model").onchange=updateInfo;
$("profile").onsubmit=e=>{
  e.preventDefault();
  const name=$("alias").value.trim(), model=$("modelName").value.trim(),key=$("key").value.trim();
  if(!name||!/^[a-zA-Z0-9_.:/-]{1,160}$/.test(model)||key.length<8){$("key").setCustomValidity("Kiểm tra tên, model ID và API key.");$("key").reportValidity();$("key").setCustomValidity("");return}
  if([...state.saved,...state.custom.values()].some(x=>x.name.toLocaleLowerCase()===name.toLocaleLowerCase())){
    $("alias").setCustomValidity("Tên này đã có. Chọn tên khác.");$("alias").reportValidity();$("alias").setCustomValidity("");return;
  }
  const id="local-"+(++state.serial);
  state.custom.set(id,{id,name,model,key,provider:$("provider").value});
  $("profile").reset();$("setup").open=false;renderModels(id);
};
$("remove").onclick=()=>{state.custom.delete($("model").value);renderModels("cloudflare")};
$("out").onclick=async()=>{state.custom.clear();try{await api("/logout",{});location.reload()}catch{alert("Chưa xác nhận đăng xuất. Vui lòng thử lại.")}};
$("question").onsubmit=async e=>{
  e.preventDefault();
  const selected=$("model").value,p=state.custom.get(selected);
  const payload={question:$("q").value,modelId:p?"temporary":selected,graph:!$("graphOption").hidden&&$("g").checked};
  if(new URLSearchParams(location.search).get("curated_mode")==="fast")payload.fastCurated=true;
  if(p)payload.custom={provider:p.provider,model:p.model,key:p.key};
  $("result").hidden=false;const result=$("result").dataset;
  for(const key of ["release","grounded","reason","status","retrieval","timing","check","graphState","graphAdded","graphRetained","webState","webSaved","webReused","webContract","verification","curatedMode","curatedRoute"])delete result[key];$("a").textContent="Đang tìm nguồn và trả lời…";$("by").textContent="";renderSources([]);$("ask").disabled=true;
  try{
    const d=await api("/ask",payload,headers=>{result.timing=headers.get("Server-Timing")||""});
    if(d.knowledgeRelease)result.release=d.knowledgeRelease;
    result.grounded=String(d.grounded);result.reason=d.reason||"";result.status="200";result.retrieval=d.retrieval||"";result.check=d.check||"";
    result.graphState=d.graph?.state||"";result.graphAdded=String(d.graph?.added||0);result.graphRetained=String(d.graph?.retained||0);
    result.curatedMode=d.curatedMode||"";result.curatedRoute=d.curatedRoute||"";
    result.verification=d.web?.verification||d.verification||"";
    result.webContract=d.web?.contract||"";result.webState=d.web?.state||"";result.webSaved=String(d.web?.saved||0);result.webReused=String(d.web?.reused||0);
    renderSources(d.sources);
    renderAnswer(d.answer||"Model không trả về câu trả lời.",d.sources);
    $("by").textContent=d.reason==="definition"||d.reason==="comparison"?"Trích trực tiếp từ tài liệu Dylxn.":d.reason==="no_relevant"?"Chưa tìm được nguồn đủ liên quan.":d.reason==="insufficient"?"Có tài liệu cùng chủ đề, nhưng không nêu chi tiết được hỏi.":d.reason==="reference_only"?"Đoạn tham khảo, không phải câu trả lời đã xác minh.":d.reason==="unverified"?"Model chưa trả về câu trả lời có thể đối chiếu.":"Model: "+providerName(d.provider)+" · "+d.model;
    if(d.reason==="web_grounded")$("by").textContent=d.web?.reused?"Dùng lại nguồn web đã lưu.":"Trả lời từ tài liệu chính thức ngoài kho.";
    else if(d.reason==="web_reference")$("by").textContent="Nguồn tham khảo, chưa ghi vào kho.";
    else if(d.web?.state==="no_match"||d.web?.state==="insufficient")$("by").textContent="Chưa tìm được nguồn chính thức đủ rõ. Thử ghi thêm tên công nghệ hoặc thuật ngữ đầy đủ.";
    else if(d.web?.state==="budget")$("by").textContent="Đã hết thời gian cho lượt hỏi này trước khi tra xong nguồn web.";
    else if(d.web?.state)$("by").textContent="Chưa xác minh được câu trả lời từ nguồn web.";
    if(d.verification==="citation_only")$("by").textContent+=" Chỉ kiểm tra trích dẫn, chưa xác minh nội dung.";
    if(d.curatedRoute==="contrast")$("by").textContent+=" Dùng chế độ chuẩn để đối chiếu các biến thể.";
    if(d.retrieval==="degraded")$("by").textContent+=" Đang dùng kết quả tìm kiếm dự phòng.";
    if(d.graph?.retained)$("by").textContent+=" GraphRAG đã bổ sung "+d.graph.retained+" đoạn nguồn.";
    else if(payload.graph)$("by").textContent+=" GraphRAG không thêm nguồn cho câu này.";
  }catch(e){
    if(e.httpStatus===401||e.httpStatus===403){location.reload();return}
    $("a").textContent=e.message||"Không kết nối được.";
    result.status=String(e.httpStatus||0);
    result.reason=e.result?.reason||"connection_error";
    result.grounded="false";
    if(e.result?.knowledgeRelease)result.release=e.result.knowledgeRelease;
  }
  finally{$("ask").disabled=false}
};

start();
</script></body></html>`
