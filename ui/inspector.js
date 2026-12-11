const byId = id => document.getElementById(id);
let token = "", active = "", generation = 0;
const graph = document.querySelector("ctrlstep-graph");
async function read(path) {
  const response = await fetch("/v1/runs"+path,{headers:{Authorization:"Bearer "+token},cache:"no-store"});
  if (!response.ok) throw Error("Could not load runs (HTTP "+response.status+").");
  return response.json();
}
function notice(error) {byId("message").textContent=error.message;}
async function inspect(id) {
  const gen=++generation;
  const run=await read("/"+encodeURIComponent(id));
  if(gen!==generation) return;
  active=id;
  graph.run=run;
  byId("title").textContent=run.request.key;
  byId("summary").textContent=run.request.name+" · "+run.request.version+" · "+run.state;
  for(const button of byId("runs").children) button.setAttribute("aria-current",String(button.dataset.id===id));
}
async function refresh() {
  const gen=generation;
  const data=await read("");
  if(gen!==generation) return;
  byId("runs").replaceChildren();
  for (const run of data.runs) {
    const button=document.createElement("button");
    button.textContent=run.key;
    button.dataset.id=run.id;
    button.onclick=()=>inspect(run.id).catch(notice);
    byId("runs").append(button);
  }
  byId("message").textContent=data.runs.length ? "" : "No runs have been submitted.";
  byId("login").hidden=true;
  byId("disconnect").hidden=false;
  byId("workspace").hidden=false;
  if(active) await inspect(active);
}
byId("login").onsubmit=async e=>{
  e.preventDefault();
  token=byId("token").value;
  byId("token").value="";
  try{await refresh();}catch(e){token="";notice(e);}
};
byId("refresh").onclick=()=>refresh().catch(notice);
byId("disconnect").onclick=()=>{
  ++generation;
  token="";active="";graph.run=null;
  byId("workspace").hidden=true;
  byId("disconnect").hidden=true;
  byId("login").hidden=false;
  byId("runs").replaceChildren();
  byId("title").textContent="Select a run";
  byId("summary").textContent="";byId("message").textContent="";
};
