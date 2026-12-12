# Website motion sources

`main.js` (Lenis + GSAP ScrollTrigger/SplitText + anime.js), `scene.js` (Three.js hero) and `chart.js` (ECharts "Moments found") are bundled into `../js/`.

Rebuild after editing:

    npm i three@0.187.0 gsap@3.15.1 lenis@1.3.30 animejs@5 echarts@6 esbuild
    node src/build.mjs

Plain (non-module) scripts so the page also works when opened straight from disk (file://).
