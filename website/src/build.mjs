// Run from the website folder after `npm i three@0.187.0 gsap@3.15.1 lenis@1.3.30 animejs@5 echarts@6 esbuild`:  node src/build.mjs
import * as esbuild from "esbuild";
const common = { bundle: true, format: "iife", minify: true, target: ["es2020"], legalComments: "none", logLevel: "info" };
await esbuild.build({ ...common, entryPoints: ["src/main.js"], outfile: "js/main.js" });
await esbuild.build({ ...common, entryPoints: ["src/scene-entry.js"], outfile: "js/scene.js" });
await esbuild.build({ ...common, entryPoints: ["src/tex.js"], outfile: "js/tex.js" });
await esbuild.build({ ...common, entryPoints: ["src/chart-entry.js"], outfile: "js/chart.js" });
