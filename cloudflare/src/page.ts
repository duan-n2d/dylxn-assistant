export const PAGE = `<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dylxn Assistant</title>
<style>
:root{font:16px/1.5 system-ui,sans-serif;color-scheme:light;color:#1a2440;background:#f3f5fb}
body{max-width:48rem;margin:2rem auto;padding:0 1rem}header{display:flex;align-items:center;justify-content:space-between;gap:.75rem}h1{margin:.1rem 0;font-size:1.9rem}p{margin:.45rem 0 1rem}.card{background:white;border:1px solid #dce1eb;border-radius:14px;padding:1.15rem;margin:1rem 0}
label{display:block;font-weight:650}textarea,input,select{display:block;width:100%;box-sizing:border-box;font:inherit;padding:.6rem;border:1px solid #a0abc1;border-radius:8px;margin:.3rem 0 .8rem;background:white;color:#1a2440}
button{font:inherit;font-weight:650;padding:.55rem 1rem;border-radius:8px;border:1px solid #9aa8c0;background:white;color:#1a2440;cursor:pointer}
input[type=checkbox]{display:inline;width:auto;margin:0 .35rem .9rem 0}button.primary{background:#2448ae;color:white;border-color:#2448ae}button:disabled{cursor:wait;opacity:.6}[hidden]{display:none!important}.row{display:flex;gap:.55rem;flex-wrap:wrap}.muted{color:#4b566f;font-size:.92rem}.status{min-height:1.5rem}.answer{white-space:pre-wrap;overflow-wrap:anywhere}li{margin:.4rem 0}a{color:#2448ae}.source-details{overflow-wrap:anywhere}.source-details p{margin:.35rem 0 .65rem}.source-details summary{cursor:pointer}.example{margin:.4rem 0 .8rem} @media(max-width:480px){body{margin:1.1rem auto;padding:0 .75rem}.card{padding:.85rem}h1{font-size:1.55rem}button{min-height:44px}#ask,#openInvite{width:100%}}
</style></head><body>
<header><div><h1>Dylxn Assistant</h1><p class="muted">Hỏi đáp từ kho tài liệu Dylxn</p></div><button id="out" type="button" hidden>Đăng xuất</button></header>
<section class="card" id="gate"><p id="status" class="status" role="status">Đang kiểm tra đăng nhập…</p><button id="openInvite" class="primary" type="button" hidden>Mở phiên Dylxn</button></section>
<main id="main" hidden>
<details class="card" id="pairing">
<summary>Mở trên thiết bị khác</summary>
<p class="muted">Tạo link riêng từ thiết bị đã đăng nhập. Mở link trên điện thoại hoặc laptop kia và bấm <strong>Mở phiên Dylxn</strong>. Link dùng một lần và hết hạn sau tối đa 5 phút.</p>
<button id="pairStart" type="button">Tạo link dùng một lần</button>
<div class="row example" id="pairControls" hidden>
<button id="pairCopy" type="button">Sao chép link</button>
<button id="pairShare" type="button" hidden>Chia sẻ từ thiết bị này</button>
</div>
<label id="pairManual" hidden>Link đăng nhập riêng<input id="pairValue" type="url" readonly autocomplete="off"></label>
<p id="pairStatus" class="muted status" role="status"></p>
</details>
<section class="card"><label for="model">Model trả lời</label><select id="model"></select>
<p class="muted" id="modelInfo"></p>
<label for="fallbackModel">Model API dự phòng khi không đủ nguồn</label><select id="fallbackModel"></select>
<p class="muted" id="fallbackInfo">Tắt: không gọi API dự phòng.</p>
<details id="setup"><summary>Thêm model bằng API key</summary>
<p class="muted">Chọn model có sẵn hoặc tự nhập. Key chỉ giữ trong tab này và dùng khi bạn hỏi. Cả hai model có thể dùng chung một key OpenRouter.</p>
<form id="profile">
<label>Model có sẵn<select id="modelPreset">
<option value="custom">Tự nhập model</option>
<option value="both">Thêm cả hai model OpenRouter</option>
<option value="muse">OpenRouter · Muse Ember 1.1 (free)</option>
<option value="router">OpenRouter · Free Router</option>
</select></label>
<div id="customFields">
<label>Tên hiển thị<input id="alias" maxlength="60" required placeholder="Ví dụ: Gemini cá nhân"></label>
<label>Nhà cung cấp<select id="provider"><option value="gemini">Google Gemini</option><option value="openrouter">OpenRouter</option></select></label>
<label>Model ID<input id="modelName" maxlength="160" required placeholder="Model ID từ nhà cung cấp"></label>
</div>
<label>API key nhà cung cấp<input id="key" type="password" required maxlength="512" autocomplete="off"></label>
<button type="submit">Thêm và chọn làm model dự phòng</button>
</form></details>
<button id="remove" type="button" hidden>Xóa model đang chọn khỏi tab</button>
</section>
<form class="card" id="question">
<label>Câu hỏi<textarea id="q" rows="3" maxlength="2000" required placeholder="Ví dụ: Graph Engineer là gì?"></textarea></label>
<p class="muted">Có tài liệu về Graph, RAG và Data Modeling.<span id="webNotice" hidden> Nếu kho thiếu, app sẽ tra danh mục tài liệu chính thức đã chọn, không tìm toàn web.</span></p>
<div class="example row" aria-label="Câu gợi ý">
<button data-question="Graph Engineer là gì?" type="button">Graph Engineer</button>
<button data-question="SCD Type 2 lưu lịch sử thế nào?" type="button">SCD Type 2</button>
<button data-question="Hybrid search trong RAG là gì?" type="button">Hybrid search</button>
<button data-question="OLTP là gì?" type="button">OLTP</button>
</div><label id="graphOption" class="muted" hidden><input id="g" type="checkbox"> Thử tìm thêm qua quan hệ (GraphRAG)</label>
<button id="ask" class="primary" type="submit">Hỏi</button>
</form>
<section id="result" class="card" hidden aria-live="polite">
<div id="a" class="answer"></div><p id="by" class="muted"></p><div id="sourceBox" hidden><h2>Nguồn gửi cho model</h2><ol id="sources"></ol></div>
</section></main>
<script>
const $=id=>document.getElementById(id);
const state={saved:[],custom:new Map(),serial:0,invite:null,pairUrl:null,pairUntil:0,pairTimer:null};
const providerName=p=>({cloudflare:"Cloudflare",gemini:"Google Gemini",openrouter:"OpenRouter"}[p]||p);
const presets=new Map([
  ["muse",{id:"local-preset-muse",name:"OpenRouter · Muse Ember 1.1 (free)",model:"meta/muse-ember-1.1:free"}],
  ["router",{id:"local-preset-router",name:"OpenRouter · Free Router",model:"openrouter/free"}]
]);
function showCustomFields(){
  const manual=$("modelPreset").value==="custom";
  $("customFields").hidden=!manual;
  for(const id of ["alias","provider","modelName"])$(id).disabled=!manual;
}
function availableName(base,id){
  const names=new Set([...state.saved,...state.custom.values()].filter(p=>p.id!==id).map(p=>p.name.toLocaleLowerCase()));
  let name=base,n=1;
  while(names.has(name.toLocaleLowerCase()))name=base+" ("+(++n)+")";
  return name;
}
function fallbackFailure(f){
  const prefix=" API dự phòng ("+providerName(f.provider)+"): ";
  if(f.state==="provider_http"){
    const code=f.httpStatus;
    const messages={400:"Nhà cung cấp không chấp nhận yêu cầu hoặc cấu hình tìm web.",401:"Nhà cung cấp không chấp nhận API key.",402:"Không đủ credit hoặc đã chạm hạn mức chi tiêu của key.",403:"Key hoặc tài khoản không có quyền gọi model/công cụ này.",404:"Không tìm thấy model hoặc đường gọi API.",429:"Đã chạm giới hạn lượt gọi. Vui lòng đợi trước khi thử lại.",503:"Nhà cung cấp hiện không có endpoint khả dụng."};
    return prefix+"HTTP "+code+". "+(messages[code]||"Nhà cung cấp từ chối hoặc gặp lỗi khi xử lý yêu cầu.");
  }
  if(f.state==="timeout"||f.state==="budget")return prefix+"hết thời gian xử lý.";
  if(f.state==="transport")return prefix+"không kết nối được với nhà cung cấp.";
  if(f.state==="truncated")return prefix+"câu trả lời bị cắt trước khi hoàn thành.";
  return prefix+"phản hồi trống hoặc không hợp lệ.";
}
function updateInfo(){
  const id=$("model").value,p=state.custom.get(id)||state.saved.find(x=>x.id===id);
  const fallbackId=$("fallbackModel").value,f=state.custom.get(fallbackId)||state.saved.find(x=>x.id===fallbackId);
  const removable=state.custom.has(id)?id:state.custom.has(fallbackId)?fallbackId:null;
  $("remove").hidden=!removable;$("remove").dataset.profile=removable||"";
  if(removable)$("remove").textContent="Xóa "+state.custom.get(removable).name+" khỏi tab";
  $("modelInfo").textContent=!p?"":p.provider==="cloudflare"
    ?"Model có sẵn, không cần API key."
    :providerName(p.provider)+" · "+p.model+". Nhà cung cấp nhận câu hỏi và đoạn nguồn liên quan; có thể tính phí theo key.";
  $("fallbackInfo").textContent=!f?"Tắt: không gọi API dự phòng.":f.model+". "+providerName(f.provider)+
    (f.provider==="openrouter"?" có thể tìm web qua Exa.":" trả lời theo kiến thức model, không bật tìm web.")+
    " Chỉ gửi câu hỏi, không gửi tài liệu Dylxn. Có thể phát sinh phí.";
}
function renderModels(selected,fallbackSelected=$("fallbackModel").value){
  const s=$("model"),f=$("fallbackModel");s.replaceChildren();f.replaceChildren(new Option("Tắt", ""));
  for(const p of [...state.saved,...state.custom.values()]) s.add(new Option(p.name,p.id));
  for(const p of [...state.saved,...state.custom.values()]) if(p.provider!=="cloudflare")f.add(new Option(p.name,p.id));
  if(selected&&Array.from(s.options).some(o=>o.value===selected))s.value=selected;
  if(Array.from(f.options).some(o=>o.value===fallbackSelected))f.value=fallbackSelected;
  updateInfo();
}
async function api(path,body,onHeaders){
  const r=await fetch(path,body===undefined?{cache:"no-store"}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  if(onHeaders)onHeaders(r.headers);
  const d=await r.json().catch(()=>null);
  if(!r.ok||!d){
    const err=Error(d?.detail||("Không nhận được phản hồi hợp lệ ("+r.status+")."));
    err.httpStatus=r.status;err.result=d;throw err;
  }
  return d;
}
function takeInvite(){
  const invite=new URLSearchParams(location.hash.slice(1)).get("mo");
  if(!invite)return;
  state.invite=invite;
  history.replaceState(null,"",location.pathname+location.search);
}
async function start(){
  takeInvite();
  try{
    const config=await api("/models");
    state.saved=config.models;
    $("graphOption").hidden=config.graphTrial!==true;
    $("webNotice").hidden=config.webDocs!==true;
    state.invite=null;
    $("openInvite").hidden=true;
    $("gate").hidden=true;$("main").hidden=false;$("out").hidden=false;
    renderModels("cloudflare");
  }catch(e){
    $("gate").hidden=false;$("main").hidden=true;$("out").hidden=true;
    $("openInvite").hidden=!state.invite;
    $("status").textContent=state.invite?"Bấm để dùng link đăng nhập một lần.":e.message+" Nếu đã hết phiên, mở link mới trong chat.";
  }
}
$("openInvite").onclick=async()=>{
  if(!state.invite)return;
  $("openInvite").disabled=true;
  $("status").textContent="Đang mở phiên…";
  try{
    await api("/session",{invite:state.invite});
    state.invite=null;
    await start();
  }catch(e){$("status").textContent=e.message}
  finally{$("openInvite").disabled=false}
};
function clearPair(){
  if(state.pairTimer)clearTimeout(state.pairTimer);
  state.pairTimer=null;state.pairUrl=null;state.pairUntil=0;
  $("pairValue").value="";$("pairControls").hidden=true;$("pairManual").hidden=true;
}
function pairLink(){
  if(state.pairUntil>Date.now())return state.pairUrl;
  clearPair();$("pairStatus").textContent="Link đã hết hạn. Tạo link mới.";return null;
}
$("pairStart").onclick=async()=>{
  if(state.pairUrl&&state.pairUntil>Date.now()){
    $("pairStatus").textContent="Đã có link đang dùng được. Sao chép link bên dưới.";return;
  }
  clearPair();$("pairStart").disabled=true;$("pairStatus").textContent="Đang tạo link…";
  try{
    const d=await api("/pair",{}), url=new URL(d.url),frag=new URLSearchParams(url.hash.slice(1));
    if(url.origin!==location.origin||url.pathname!=="/"||!frag.get("mo")||!Number.isFinite(d.expiresIn)||d.expiresIn<=0)throw Error("Link không hợp lệ.");
    state.pairUrl=url.href;state.pairUntil=Date.now()+d.expiresIn*1000;
    $("pairControls").hidden=false;$("pairShare").hidden=typeof navigator.share!=="function";
    $("pairStatus").textContent="Link sẵn sàng. Chỉ mở trên thiết bị của bạn.";
    state.pairTimer=setTimeout(()=>{clearPair();$("pairStatus").textContent="Link đã hết hạn. Tạo link mới.";},d.expiresIn*1000);
  }catch(e){$("pairStatus").textContent=e.message}
  finally{$("pairStart").disabled=false}
};
$("pairCopy").onclick=async()=>{
  const link=pairLink();if(!link)return;
  try{await navigator.clipboard.writeText(link);$("pairStatus").textContent="Đã sao chép. Mở link trên thiết bị kia.";}
  catch{$("pairManual").hidden=false;$("pairValue").value=link;$("pairValue").select();$("pairStatus").textContent="Hãy sao chép link đã chọn.";}
};
$("pairShare").onclick=async()=>{
  const link=pairLink();if(!link)return;
  try{await navigator.share({title:"Mở Dylxn trên thiết bị của bạn",url:link})}
  catch(e){if(e.name!=="AbortError")$("pairStatus").textContent="Không mở được chia sẻ. Dùng nút Sao chép link.";}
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
      if(x.origin==="provider"||["kafka.apache.org","airflow.apache.org","docs.getdbt.com","duckdb.org","learn.microsoft.com"].includes(u.hostname)){
        const link=document.createElement("a");link.href=u.href;link.textContent=x.origin==="provider"?"Mở nguồn nhà cung cấp ↗":"Mở tài liệu chính thức ↗";
        link.target="_blank";link.rel="noopener noreferrer";d.append(link);
      }
    }
    li.append(d);$("sources").append(li);
  });
}
$("model").onchange=updateInfo;
$("fallbackModel").onchange=updateInfo;
$("modelPreset").onchange=showCustomFields;
$("profile").onsubmit=e=>{
  e.preventDefault();
  const preset=$("modelPreset").value;
  const name=$("alias").value.trim(), model=$("modelName").value.trim(),key=$("key").value.trim();
  if(!/^[!-~]{8,512}$/.test(key)||(preset==="custom"&&(!name||!/^[a-zA-Z0-9_.:/-]{1,160}$/.test(model)))){$("key").setCustomValidity("Kiểm tra tên, model ID và API key.");$("key").reportValidity();$("key").setCustomValidity("");return}
  let added;
  if(preset==="custom"){
    if([...state.saved,...state.custom.values()].some(x=>x.name.toLocaleLowerCase()===name.toLocaleLowerCase())){
      $("alias").setCustomValidity("Tên này đã có. Chọn tên khác.");$("alias").reportValidity();$("alias").setCustomValidity("");return;
    }
    added="local-"+(++state.serial);
    state.custom.set(added,{id:added,name,model,key,provider:$("provider").value});
  }else{
    const chosen=preset==="both"?[...presets.values()]:[presets.get(preset)].filter(Boolean);
    if(!chosen.length)return;
    for(const p of chosen)state.custom.set(p.id,{...p,name:availableName(p.name,p.id),key,provider:"openrouter"});
    added=chosen[0].id;
  }
  $("profile").reset();showCustomFields();$("setup").open=false;renderModels($("model").value,added);
};
$("remove").onclick=()=>{state.custom.delete($("remove").dataset.profile);renderModels($("model").value)};
$("out").onclick=async()=>{state.custom.clear();clearPair();try{await api("/logout",{});location.reload()}catch{location.reload()}};
$("question").onsubmit=async e=>{
  e.preventDefault();
  const selected=$("model").value,p=state.custom.get(selected);
  const payload={question:$("q").value,modelId:p?"temporary":selected,graph:!$("graphOption").hidden&&$("g").checked};
  if(new URLSearchParams(location.search).get("curated_mode")==="fast")payload.fastCurated=true;
  if(p)payload.custom={provider:p.provider,model:p.model,key:p.key};
  const fallbackId=$("fallbackModel").value,f=state.custom.get(fallbackId);
  if(fallbackId)payload.fallbackModelId=f?"temporary":fallbackId;
  if(f)payload.fallbackCustom={provider:f.provider,model:f.model,key:f.key};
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
    if(d.reason==="api_fallback")$("a").textContent=d.answer;
    else renderAnswer(d.answer||"Model không trả về câu trả lời.",d.sources);
    $("by").textContent=d.reason==="definition"||d.reason==="comparison"?"Trích trực tiếp từ tài liệu Dylxn.":d.reason==="no_relevant"?"Chưa tìm được nguồn đủ liên quan.":d.reason==="insufficient"?"Có tài liệu cùng chủ đề, nhưng không nêu chi tiết được hỏi.":d.reason==="reference_only"?"Đoạn tham khảo, không phải câu trả lời đã xác minh.":d.reason==="unverified"?"Model chưa trả về câu trả lời có thể đối chiếu.":"Model: "+providerName(d.provider)+" · "+d.model;
    if(d.reason==="web_grounded")$("by").textContent=d.web?.reused?"Dùng lại nguồn web đã lưu.":"Trả lời từ tài liệu chính thức ngoài kho.";
    else if(d.reason==="web_reference")$("by").textContent="Nguồn tham khảo, chưa ghi vào kho.";
    else if(d.web?.state==="no_match"||d.web?.state==="insufficient")$("by").textContent="Chưa tìm được nguồn chính thức đủ rõ. Thử ghi thêm tên công nghệ hoặc thuật ngữ đầy đủ.";
    else if(d.web?.state==="budget")$("by").textContent="Đã hết thời gian cho lượt hỏi này trước khi tra xong nguồn web.";
    else if(d.web?.state)$("by").textContent="Chưa xác minh được câu trả lời từ nguồn web.";
    if(d.reason==="api_fallback")$("by").textContent="API dự phòng: "+providerName(d.provider)+" · "+d.model+". "+
      (d.fallback?.state==="provider_references"?"Nguồn do nhà cung cấp trả về; Dylxn chưa kiểm chứng.":"Model không trả nguồn kiểm chứng được. ")+" Không ghi vào kho.";
    else if(d.fallback?.state)$("by").textContent+=fallbackFailure(d.fallback);
    else if(!fallbackId&&(d.reason==="no_relevant"||d.reason==="insufficient"||d.reason==="web_reference"))$("by").textContent+=" Bạn có thể chọn model API dự phòng ở trên.";
    if(d.curatedRoute==="contrast")$("by").textContent+=" Dùng chế độ chuẩn để đối chiếu các biến thể.";
    if(d.retrieval==="degraded")$("by").textContent+=" Đang dùng kết quả tìm kiếm dự phòng.";
    if(d.graph?.retained)$("by").textContent+=" GraphRAG đã bổ sung "+d.graph.retained+" đoạn nguồn.";
    else if(payload.graph)$("by").textContent+=" GraphRAG không thêm nguồn cho câu này.";
  }catch(e){
    $("a").textContent=e.message||"Không kết nối được.";
    result.status=String(e.httpStatus||0);
    result.reason=e.result?.reason||"connection_error";
    result.grounded="false";
    if(e.result?.knowledgeRelease)result.release=e.result.knowledgeRelease;
  }
  finally{$("ask").disabled=false}
};
window.addEventListener("hashchange",()=>{if(location.hash.startsWith("#mo="))start()});
start();
</script></body></html>`
