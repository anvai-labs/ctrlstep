// Copyright 2026 CtrlStep contributors. SPDX-License-Identifier: Apache-2.0
// Shared run inspector, driven by the GET /v1/runs/{id} response.
class CtrlStepGraph extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: "open"});
  }

  set run(run) {
    const root = this.shadowRoot;
    root.replaceChildren();
    if (!run) return;
    const style = document.createElement("style");
    style.textContent = `
      :host {display:block;color:#17283a;font:14px system-ui,sans-serif}
      .plot {overflow:auto;background:#f6f9fa;border:1px solid #d9e2e6;border-radius:8px}
      svg {display:block;margin:auto}
      g[role=button] {cursor:pointer;outline:none}
      g[role=button]:focus rect, g[aria-pressed=true] rect {stroke:#0a716c;stroke-width:2.5}
      text {pointer-events:none}
      pre {white-space:pre-wrap;overflow-wrap:anywhere;margin:0;background:#f4f7f8;padding:12px;border-radius:6px}
      h4 {font-size:14px;margin:16px 0 7px}
    `;
    const plot = document.createElement("div");
    plot.className = "plot";
    const inspector = document.createElement("section");
    inspector.setAttribute("aria-live","polite");
    root.append(style, plot, inspector);

    const definitions = new Map(run.request.tasks.map(t => [t.id, t]));
    const states = new Map(run.tasks.map(t => [t.id, t]));
    const levels = new Map();
    function level(id) {
      if (!levels.has(id)) {
        const parents = definitions.get(id).needs || [];
        levels.set(id, parents.length ? 1 + Math.max(...parents.map(level)) : 0);
      }
      return levels.get(id);
    }
    const columns = [];
    for (const id of definitions.keys()) (columns[level(id)] ??= []).push(id);
    const rows = Math.max(...columns.map(col => col.length));
    const height = rows * 84 + 12;
    const width = columns.length * 218 - 24;
    const positions = new Map();
    columns.forEach((column, x) => column.forEach((id, y) => {
      positions.set(id,{x:16+x*218, y:18+(rows-column.length)*42+y*84});
    }));

    function svgElement(tag, attrs) {
      const el = document.createElementNS("http://www.w3.org/2000/svg",tag);
      for (const [key,value] of Object.entries(attrs)) el.setAttribute(key, String(value));
      return el;
    }
    const svg = svgElement("svg",{width,height,viewBox:`0 0 ${width} ${height}`,
      role:"group","aria-label":"Workflow dependencies, ordered from left to right"});
    plot.append(svg);
    const defs = svgElement("defs",{});
    const arrow = svgElement("marker",{id:"head",viewBox:"0 0 6 6",refX:5,refY:3,
      markerWidth:5,markerHeight:5,orient:"auto"});
    arrow.append(svgElement("path",{d:"M0 0L6 3L0 6Z",fill:"#647a88"}));
    defs.append(arrow);
    svg.append(defs);
    for (const t of definitions.values()) {
      for (const parent of t.needs || []) {
        const p = positions.get(parent), q = positions.get(t.id);
        const x1=p.x+160, y1=p.y+28, x2=q.x-2, y2=q.y+28, mid=(x1+x2)/2;
        svg.append(svgElement("path",{d:`M${x1} ${y1} C${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`,
          fill:"none",stroke:"#647a88","stroke-width":1.5,"marker-end":"url(#head)","data-edge":parent+" "+t.id}));
      }
    }
    const colors = {succeeded:"#147363",leased:"#235da5",ready:"#945800",
      failed:"#aa353c",cancelled:"#6f5862",blocked:"#546473"};
    for (const [id,{x,y}] of positions) {
      const task = states.get(id);
      const desc = definitions.get(id);
      const label = `${id}, ${task.state}, attempt ${task.attempt}`;
      const g = svgElement("g",{role:"button",tabindex:"0","aria-label":label,"aria-pressed":false});
      g.append(svgElement("rect",{x,y,width:160,height:56,rx:8,fill:"white",stroke:"#b7c7cd"}));
      const title = svgElement("title",{});
      title.textContent = label;
      const name = svgElement("text",{x:x+12,y:y+22,"font-weight":650,fill:"#193344"});
      name.textContent = id.length>17 ? id.slice(0,16)+"…" : id;
      const status = svgElement("text",{x:x+12,y:y+43,"font-size":12,fill:colors[task.state] || "#334"});
      status.textContent = task.state+" · attempt "+task.attempt;
      g.append(title,name,status);
      function select() {
        svg.querySelectorAll("g[aria-pressed]").forEach(el=>el.setAttribute("aria-pressed",String(el===g)));
        const head = document.createElement("h4");
        head.textContent = id+" · "+desc.activity;
        const detail = document.createElement("pre");
        detail.textContent = JSON.stringify({parents:desc.needs || [],output:task.output,
          events:run.events.filter(e=>e.task===id).map(e=>({kind:e.kind,at:e.at,detail:e.detail}))},null,2);
        inspector.replaceChildren(head,detail);
      }
      g.onclick = select;
      g.onkeydown = e => {if(e.key==="Enter" || e.key===" "){e.preventDefault();select();}};
      svg.append(g);
    }
  }
}
customElements.define("ctrlstep-graph",CtrlStepGraph);
