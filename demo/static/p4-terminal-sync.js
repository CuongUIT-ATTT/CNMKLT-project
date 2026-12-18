(() => {
"use strict";
const $=id=>document.getElementById(id);
const input=$("cli-input"),screen=$("cli-output"),form=$("cli-form"),state=$("cli-state");
const commands=new Map([
 ["make validate-config","validate-config"],["make static-contract","static-contract"],["make controller-dry-run","controller-dry-run"]
]);
const nav=[];
let idx=0,busy=false;
function mark(label,kind){state.textContent=label;state.dataset.status=kind;}
function draw(tag,value,cls=""){
 const follow=screen.scrollHeight-screen.scrollTop-screen.clientHeight<=32;
 const node=document.createElement(tag);node.textContent=value;if(cls)node.className=cls;screen.append(node);
 if(follow||cls==="cli-command")screen.scrollTop=screen.scrollHeight;
 return node;
}
function update(node,value){
 if(node.textContent===value)return;
 const follow=screen.scrollHeight-screen.scrollTop-screen.clientHeight<=36;
 node.textContent=value;if(follow)screen.scrollTop=screen.scrollHeight;
}
async function api(url,opts={}){
 const r=await fetch(url,{cache:"no-store",signal:AbortSignal.timeout(5000),...opts});
 if(!r.ok){let detail;try{detail=(await r.json()).error;}catch{}throw new Error(detail||"HTTP "+r.status);}
 return r.json();
}
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const sync=(name,detail)=>document.dispatchEvent(new CustomEvent("p4:"+name,{detail}));
const labels={pending:"CHỜ",running:"ĐANG CHẠY",pass:"ĐẠT",fail:"KHÔNG ĐẠT",skipped:"BỎ QUA"};
function showRun(d){
 return d.steps.map(s=>{
   const code=Number.isInteger(s.code)?" · mã thoát "+s.code:"";
   return "["+(labels[s.status]||s.status)+"] $ "+s.command+code+(s.output?"\n"+s.output.trimEnd():"");
 }).join("\n\n");
}
async function g0(target,out){
 const ack=await api("/api/verify/start",{method:"POST",headers:{"Content-Type":"application/json","X-P4-Console":"live-check"},body:JSON.stringify({target})});
 update(out,"Ubuntu đã nhận lượt "+ack.run_id.slice(0,8)+".");
 const start=Date.now();
 let seen=false;
 while(Date.now()-start<100000){
   let d;
   try{d=await api("/static/p4-g0-progress.json");}catch{await sleep(350);continue;}
   if(d.run_id!==ack.run_id){
     if(!seen&&Date.now()-start>9000)throw new Error("Không nhận được đầu ra của lượt này. Gõ status để kiểm tra lại.");
     await sleep(350);continue;
   }
   seen=true;
   sync("g0-progress",d);
   const last=d.status!=="running";
   update(out,showRun(d)+(last?"\n\nKết quả: "+(labels[d.status]||d.status)+". ID "+d.run_id.slice(0,8):""));
   if(last)return d.status==="pass";
   await sleep(350);
 }
 throw new Error("Hết thời gian theo dõi. Gõ status để kiểm tra lại.");
}
async function probe(out){
 const p=await api("/api/live-services");
 sync("probe-result",p);
 const lines=[["GET :8081/demo-probe",p.backend_data_8081],["GET :8082/health",p.health_endpoint_8082]];
 update(out,lines.map(([cmd,r])=>"$ "+cmd+"\n"+(r.status_code?"HTTP "+r.status_code:"Không có phản hồi HTTP")+" · "+r.latency_ms+" ms\n"+(r.error||r.body||"Không có nội dung")).join("\n\n"));
 return lines.every(([,v])=>v.ok);
}
const help=[
 "make validate-config       Kiểm tra cấu hình",
 "make static-contract       Kiểm tra hợp đồng P4",
 "make controller-dry-run    Chạy controller ở chế độ dry-run",
 "probe                      Gửi HTTP GET thật tới :8081 và :8082",
 "status                     Xem tiến độ hoặc kết quả kiểm tra gần nhất",
 "clear                      Xóa nhật ký trên trình duyệt",
 "Lệnh ngoài danh sách không được gửi tới máy lab."
].join("\n");
form.addEventListener("submit",async e=>{
 e.preventDefault();if(busy)return;
 const raw=input.value.trim(),cmd=raw.toLowerCase().replace(/\s+/g," ");
 if(!cmd)return;
 if(nav.at(-1)!==raw){nav.push(raw);if(nav.length>70)nav.shift();}
 idx=nav.length;input.value="";
 if(cmd==="clear"){screen.replaceChildren();mark("Sẵn sàng","idle");return;}
 draw("p","p4-lab $ "+raw,"cli-command");
 const out=draw("pre","");
 if(cmd==="help"){update(out,help);return;}
 if(!commands.has(cmd)&&cmd!=="probe"&&cmd!=="status"){
   update(out,"Không hỗ trợ lệnh này. Gõ help để xem danh sách.");
   out.dataset.kind="bad";return;
 }
 const kind=commands.has(cmd)?"g0":cmd;
 let error;
 busy=true;$("cli-submit").disabled=true;mark("Đang chạy","running");update(out,"Đang chờ phản hồi…");
 sync("command",{kind,active:true});
 try{
   let ok=true;
   if(commands.has(cmd))ok=await g0(commands.get(cmd),out);
   else if(cmd==="probe")ok=await probe(out);
   else {
     const last=await api("/static/p4-g0-progress.json");update(out,"Lượt kiểm tra gần nhất · "+(labels[last.status]||last.status)+"\n\n"+showRun(last));
     ok=last.status!=="fail";
   }
   if(!ok)out.dataset.kind="bad";
   mark(ok?"Hoàn tất":"Có lỗi",ok?"pass":"fail");
 }catch(err){error=err.message;update(out,error);out.dataset.kind="bad";mark("Có lỗi","fail");}
 finally{busy=false;$("cli-submit").disabled=false;sync("command",{kind,active:false,error});}
});
document.addEventListener("p4:terminal-exec",e=>{
 if(busy)return;
 const cmd=e.detail;
 if(!commands.has(cmd)&&cmd!=="probe")return;
 input.value=cmd;form.requestSubmit();
});
let draft="";
input.addEventListener("keydown",e=>{
 if(e.key!=="ArrowUp"&&e.key!=="ArrowDown")return;
 if(!nav.length)return;
 e.preventDefault();
 if(idx===nav.length&&e.key==="ArrowUp")draft=input.value;
 idx=Math.max(0,Math.min(nav.length,idx+(e.key==="ArrowUp"?-1:1)));
 input.value=idx<nav.length?nav[idx]:draft;
 input.setSelectionRange(input.value.length,input.value.length);
});
document.querySelectorAll("[data-cli]").forEach(b=>b.addEventListener("click",()=>{input.value=b.dataset.cli;input.focus();}));
})();