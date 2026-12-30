// Only the numeric series and UTC labels for this period reach the browser.
const plot = document.querySelector(".plot[data-series]");
const series = JSON.parse(plot.dataset.series);
const labels = JSON.parse(plot.dataset.labels);
const slider = plot.querySelector("input");
const tip = plot.querySelector(".tip");
const svg = plot.querySelector("svg");
const rates = series.map(([total, failed]) => total ? failed / total * 100 : 0);
const last = rates.length - 1;
const peak = Math.max(...rates);
const ceiling = Math.max(4, Math.ceil(peak / 4) * 4);
let pinned = peak ? rates.indexOf(peak) : series.findLastIndex(([n]) => n);
let locate;

function draw() {
  const w = plot.clientWidth, h = plot.clientHeight;
  const left = 37, right = w - 9, bottom = h - 25;
  const x = i => left + (right - left) * i / last;
  const y = rate => bottom - (bottom - 10) * rate / ceiling;
  locate = e => Math.max(0, Math.min(last,
    Math.round((e.clientX - plot.getBoundingClientRect().left - left) / (right - left) * last)));
  let grid = "";
  for (let i = 0; i <= 4; i++) {
    const v = ceiling * i / 4;
    grid += `<text x="0" y="${y(v)+4}">${v}%</text>
      <path stroke="var(--hair)" stroke-dasharray="${i ? "3 4" : "none"}" d="M${left} ${y(v)}H${right}"/>`;
  }
  const ticks = w < 440 ? 3 : 6;
  for (let i = 0; i <= ticks; i++) {
    const j = Math.round(last * i / ticks);
    grid += `<text x="${x(j)}" y="${h-3}" text-anchor="${!i ? "start" : i===ticks ? "end" : "middle"}">${labels[j].slice(0,5)}</text>`;
  }
  const path = rates.map((rate, i) => (i ? "L" : "M") + x(i) + " " + y(rate)).join(" ");
  svg.innerHTML = `<defs><linearGradient id="areaFill" x2="0" y2="1">
    <stop stop-color="var(--purple)" stop-opacity=".23"/>
    <stop offset="1" stop-color="var(--purple)" stop-opacity=".018"/></linearGradient></defs>
    ${grid}<path d="${path}L${right} ${bottom}H${left}Z" fill="url(#areaFill)"/>
    <path d="${path}" stroke="var(--purple)" stroke-width="2.4" fill="none" stroke-linejoin="round"/>
    <circle cx="${right}" cy="${y(rates[last])}" r="4" fill="var(--purple)" stroke="var(--paper)"/>
    <g id="probe"></g>`;
  function inspect(i) {
    const xx = x(i), yy = y(rates[i]);
    svg.querySelector("#probe").innerHTML = `<path d="M${xx} ${yy}V${bottom}" stroke="var(--purple)" stroke-dasharray="3 3" opacity=".58"/>
      <circle cx="${xx}" cy="${yy}" r="5" fill="var(--purple)" stroke="var(--paper)" stroke-width="2"/>`;
    const [total, failed] = series[i];
    tip.textContent = labels[i] + (total ? `  ${rates[i].toFixed(2)}% · ${failed}건 실패` : " · 요청 없음");
    tip.style.left = Math.max(0, Math.min(w-tip.offsetWidth, xx-tip.offsetWidth/2)) + "px";
    const above = yy - tip.offsetHeight - 10;
    tip.style.top = (above < 0 ? yy + 10 : above) + "px";
    slider.value = i;
    slider.setAttribute("aria-valuetext", tip.textContent);
  }
  slider.onpointermove = e => { if (e.pointerType === "mouse") inspect(locate(e)); };
  slider.onpointerleave = () => inspect(pinned);
  slider.oninput = () => inspect(pinned = Number(slider.value));
  slider.onclick = e => { if (e.detail) inspect(pinned = locate(e)); };
  inspect(pinned);
}
new ResizeObserver(draw).observe(plot);
