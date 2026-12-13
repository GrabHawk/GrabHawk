// "Moments found" chart (Apache ECharts): how lively each minute of a 58 minute podcast is,
// with the three moments GrabHawk cut out. Example data, drawn when the card comes into view.
import * as echarts from "echarts/core";
import { LineChart } from "echarts/charts";
import { GridComponent, MarkAreaComponent, MarkPointComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
echarts.use([LineChart, GridComponent, MarkAreaComponent, MarkPointComponent, CanvasRenderer]);

function data() {
  // a calm talk with three clear peaks, the same every time
  let s = 7; const r = () => (s = (s * 9301 + 49297) % 233280) / 233280;
  const peaks = [[9.5, 2.2, 52], [27, 1.8, 46], [46.5, 2.4, 50]];
  const out = [];
  for (let i = 0; i <= 116; i++) {
    const m = i / 2;
    let v = 22 + Math.sin(m / 3.1) * 6 + Math.sin(m / 1.3) * 3 + r() * 9;
    peaks.forEach(([c, w, h]) => { v += h * Math.exp(-((m - c) ** 2) / (2 * w * w)); });
    out.push([m, Math.round(Math.min(98, v))]);
  }
  return out;
}

export function draw(el, still) {
  const chart = echarts.init(el, null, { renderer: "canvas" });
  const band = (a, b, name) => [{ xAxis: a, name, itemStyle: { color: "rgba(255,90,31,.14)", borderColor: "rgba(255,138,82,.7)", borderWidth: 1 } }, { xAxis: b }];
  chart.setOption({
    animation: !still, animationDuration: 2200, animationEasing: "cubicOut",
    grid: { left: 34, right: 10, top: 30, bottom: 26 },
    xAxis: { type: "value", min: 0, max: 58, interval: 10, axisLabel: { color: "#878d99", formatter: v => v + "m" }, axisLine: { lineStyle: { color: "rgba(255,255,255,.14)" } }, splitLine: { show: false } },
    yAxis: { type: "value", min: 0, max: 100, interval: 25, axisLabel: { color: "#5f6470" }, splitLine: { lineStyle: { color: "rgba(255,255,255,.06)" } } },
    series: [{
      type: "line", data: data(), smooth: .4, showSymbol: false,
      lineStyle: { width: 2.5, color: new echarts.graphic.LinearGradient(0, 0, 1, 0, [{ offset: 0, color: "#ff5a1f" }, { offset: .5, color: "#ff8a3d" }, { offset: 1, color: "#ffc266" }]) },
      areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: "rgba(255,90,31,.35)" }, { offset: 1, color: "rgba(255,90,31,0)" }]) },
      markArea: { silent: true, label: { show: false }, data: [band(7.5, 11.5), band(25, 29), band(44.5, 48.5)] },
      markPoint: {
        symbol: "roundRect", symbolSize: [38, 22], symbolOffset: [0, -16], silent: true,
        itemStyle: { color: "#3ecf8e" }, label: { color: "#08130d", fontWeight: 700, fontSize: 12, formatter: p => p.value },
        data: [{ coord: [9.5, 92], value: 92 }, { coord: [27, 88], value: 88 }, { coord: [46.5, 85], value: 85 }],
      },
    }],
  });
  addEventListener("resize", () => chart.resize());
  return chart;
}
