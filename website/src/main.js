// Motion layer for the OmniGrab website.
// Lenis smooth scroll + GSAP ScrollTrigger/SplitText, and the Three.js hero scene (loaded on demand).
// site.js still does the basics (download link, tabs, captions, lazy videos), so the page works without this file.
// Nothing here runs for people who ask their system for reduced motion.
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { SplitText } from "gsap/SplitText";
import Lenis from "lenis";
import { animate, stagger } from "animejs";

gsap.registerPlugin(ScrollTrigger, SplitText);

const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
const fine = matchMedia("(hover: hover) and (pointer: fine)").matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

if (!still) {
  document.documentElement.classList.add("fx");

  /* ---------- Lenis smooth scroll, driven by GSAP's ticker so ScrollTrigger stays in sync ---------- */
  const lenis = new Lenis({ lerp: .09, wheelMultiplier: 1, smoothWheel: true });
  lenis.on("scroll", ScrollTrigger.update);
  gsap.ticker.add(t => lenis.raf(t * 1000));
  gsap.ticker.lagSmoothing(0);
  window.lenis = lenis;
  // In-page links glide instead of jumping, and stop under the sticky header.
  $$('a[href^="#"]').forEach(a => a.addEventListener("click", e => {
    const id = a.getAttribute("href");
    const el = id.length > 1 && document.getElementById(id.slice(1));
    if (!el) return;
    e.preventDefault();
    lenis.scrollTo(el, { offset: -76, duration: 1.4 });
    history.replaceState(null, "", id);
  }));

  /* ---------- Hero: headline letters, then everything below it ---------- */
  const l1 = $(".hero h1 .l1"), l2 = $(".hero h1 .l2");
  if (l1 && l2) {
    const split = SplitText.create(l1, { type: "chars", mask: "chars" });
    gsap.timeline({ defaults: { ease: "expo.out" } })
      .from(split.chars, { yPercent: 115, rotate: 10, duration: 1.1, stagger: .03 }, .1)
      .fromTo(l2, { opacity: 0, scale: .6, filter: "blur(16px)" }, { opacity: 1, scale: 1, filter: "blur(0px)", duration: 1.3, ease: "elastic.out(1,.6)" }, .55);
  }

  /* ---------- Hero 3D scene (Three.js), only where WebGL works ---------- */
  const host = $("#gl"), hero = $(".hero");
  const hasGL = (() => { try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch { return false; } })();
  if (host && hero && hasGL) {
    // The 3D scene loads after the page is up, so it never slows the first paint.
    // Opened from disk (file://), WebGL can't use the jpg files, so the card pictures come from tex.js instead.
    const load = src => new Promise((ok, no) => { const el = document.createElement("script"); el.src = src; el.onload = ok; el.onerror = no; document.head.appendChild(el); });
    // It starts at once (the file is preloaded from <head>), so the scene shows within a moment of the page.
    Promise.resolve()
      .then(() => (location.protocol === "file:" ? load("js/tex.js") : null))
      .then(() => load("js/scene.js"))
      .then(() => window.OGScene).then(sc => {
      const s = sc && sc.start(host);
      if (!s) return;
      document.documentElement.classList.add("gl");
      ScrollTrigger.create({
        trigger: hero, start: "top top", end: "bottom top",
        onUpdate: self => s.setProgress(self.progress),
        onToggle: self => s.setActive(self.isActive),
      });
      const cv = host.querySelector("canvas");
      // The still picture underneath matches this first frame, so the swap can't be seen.
      gsap.fromTo(cv, { opacity: 0 }, { opacity: 1, duration: .5, ease: "power1.out", onComplete: () => host.classList.add("live") });
    }).catch(() => {});
  }
  // The hero copy drifts up and fades a little as you leave it.
  gsap.to(".herocopy", {
    y: -120, opacity: .2, ease: "none",
    scrollTrigger: { trigger: ".hero", start: "top top", end: "45% top", scrub: true },
  });

  /* ---------- The app window stands up as it comes into view ---------- */
  const win = $("#win");
  if (win) {
    win.style.transition = "none";
    gsap.fromTo(win, { rotateX: 22, scale: .9, y: 40 }, {
      rotateX: 0, scale: 1, y: 0, ease: "none",
      scrollTrigger: { trigger: ".stage", start: "top 95%", end: "top 25%", scrub: .6 },
    });
  }

  /* ---------- Marquee leans with scroll speed ---------- */
  const marq = $(".marq");
  if (marq) {
    const skew = gsap.quickTo(marq, "skewX", { duration: .5, ease: "power3" });
    lenis.on("scroll", ({ velocity }) => skew(gsap.utils.clamp(-12, 12, -velocity * .35)));
  }

  /* ---------- Section headings: words rise out of a mask ---------- */
  $$(".head h2, .last h2").forEach(h => {
    const box = h.closest(".rv"); if (box) box.classList.add("in");
    // Words inside the orange gradient keep the gradient on their own.
    const sp = SplitText.create(h, { type: "lines,words", mask: "lines", wordsClass: "w" });
    sp.words.forEach(w => { if (w.closest(".grad")) w.classList.add("gw"); });
    gsap.from(sp.words, { yPercent: 110, duration: 1, ease: "expo.out", stagger: .04, scrollTrigger: { trigger: h, start: "top 86%" } });
  });

  /* ---------- Card groups come in one after another ---------- */
  [".nums", ".bento", ".styles", ".feats", ".faq"].forEach(sel => $$(sel).forEach(g => {
    g.classList.remove("rv");
    const kids = [...g.children];
    kids.forEach(k => k.classList.remove("rv"));
    gsap.from(kids, {
      opacity: 0, y: 60, scale: .94, duration: 1.1, ease: "expo.out", stagger: .1, clearProps: "transform",
      scrollTrigger: { trigger: g, start: "top 85%" },
    });
  }));
  $$(".osp ol").forEach(ol => gsap.from(ol.children, { opacity: 0, x: -30, duration: .9, ease: "expo.out", stagger: .12, scrollTrigger: { trigger: ol, start: "top 85%" } }));

  /* ---------- Numbers count up ---------- */
  $$("[data-count]").forEach(el => {
    const end = +el.dataset.count, o = { v: 0 }, suf = el.dataset.suffix || "";
    el.textContent = "0";
    gsap.to(o, { v: end, duration: 1.6, ease: "power3.out", scrollTrigger: { trigger: el, start: "top 90%" },
      onUpdate: () => { el.textContent = Math.round(o.v).toLocaleString("en-US") + suf; } });
  });

  /* ---------- "Watch it work": pinned, scroll plays the cut ---------- */
  const flow = $(".flowx");
  if (flow) {
    flow.classList.remove("rv");
    const head = $(".tl .head", flow), segs = $$(".tl .seg", flow), outs = $$(".outs figure", flow), sc = $(".arrowx span", flow);
    const mm = gsap.matchMedia();
    mm.add("(min-width: 981px) and (min-height: 700px)", () => {
      head.style.animation = "none";
      gsap.set(segs, { opacity: .12, scaleY: .6 });
      gsap.set(outs, { opacity: 0, y: 140, rotate: i => [-9, 0, 9][i], scale: .85 });
      const tl = gsap.timeline({
        defaults: { ease: "none" },
        scrollTrigger: { trigger: flow, start: "center center+=34", end: "+=1600", pin: true, scrub: .8, anticipatePin: 1 },
      });
      tl.fromTo(head, { left: "2%" }, { left: "98%", duration: 10 }, 0);
      // Each found moment lights up as the play head passes it, and its Short flies in.
      [[1.0, 0], [4.2, 1], [7.4, 2]].forEach(([at, i]) => {
        tl.to(segs[i], { opacity: 1, scaleY: 1, duration: .8, ease: "back.out(3)" }, at)
          .to(sc, { rotate: "+=180", scale: 1.25, duration: .5, ease: "power2.out" }, at + .3)
          .to(sc, { scale: 1, duration: .5 }, at + .8)
          .to(outs[i], { opacity: 1, y: 0, rotate: 0, scale: 1, duration: 1.6, ease: "power3.out" }, at + .4);
      });
      tl.to({}, { duration: 1 });
      return () => { head.style.animation = ""; };
    });
    mm.add("(max-width: 980px), (max-height: 699px)", () => {
      gsap.from(outs, { opacity: 0, y: 80, rotate: i => [-6, 0, 6][i], duration: 1.1, ease: "expo.out", stagger: .12, scrollTrigger: { trigger: ".outs", start: "top 85%" } });
    });
  }

  /* ---------- Pointer: cards lean in 3D, orange buttons pull toward it ---------- */
  if (fine) {
    $$(".bento .card, .feat, .sty, .outs .ph, .lwin").forEach(el => {
      const max = el.classList.contains("hz") || el.classList.contains("lwin") ? 3 : 7;
      const rx = gsap.quickTo(el, "rotateX", { duration: .6, ease: "power3" });
      const ry = gsap.quickTo(el, "rotateY", { duration: .6, ease: "power3" });
      el.addEventListener("pointermove", e => {
        const r = el.getBoundingClientRect();
        ry(((e.clientX - r.left) / r.width - .5) * max * 2); rx(-((e.clientY - r.top) / r.height - .5) * max * 2);
      });
      el.addEventListener("pointerleave", () => { rx(0); ry(0); });
    });
    $$(".cta .btn.go").forEach(b => {
      const x = gsap.quickTo(b, "x", { duration: .4, ease: "power3" }), y = gsap.quickTo(b, "y", { duration: .4, ease: "power3" });
      b.addEventListener("pointermove", e => { const r = b.getBoundingClientRect(); x((e.clientX - r.left - r.width / 2) * .25); y((e.clientY - r.top - r.height / 2) * .35); });
      b.addEventListener("pointerleave", () => { gsap.to(b, { x: 0, y: 0, duration: .9, ease: "elastic.out(1,.4)" }); });
    });
  }


  /* ---------- Reading progress along the top ---------- */
  gsap.to(".sprog", { scaleX: 1, ease: "none", scrollTrigger: { start: 0, end: "max", scrub: .3 } });

  /* ---------- Section lines under the headings: words come out of a blur ---------- */
  $$(".head .sub").forEach(p => {
    const sp = SplitText.create(p, { type: "words" });
    gsap.from(sp.words, { opacity: 0, filter: "blur(8px)", y: 8, duration: .8, ease: "power2.out", stagger: .018, scrollTrigger: { trigger: p, start: "top 88%" } });
  });

  /* ---------- Clicks on the orange buttons throw a few sparks ---------- */
  $$(".btn.go").forEach(b => b.addEventListener("click", e => {
    for (let k = 0; k < 10; k++) {
      const s = document.createElement("i"); s.setAttribute("aria-hidden", "true");
      s.style.cssText = `position:fixed;z-index:90;left:${e.clientX - 1}px;top:${e.clientY - 9}px;width:2px;height:9px;border-radius:2px;background:#ffb14a;pointer-events:none;rotate:${k * 36}deg;transform-origin:50% 100%`;
      document.body.appendChild(s);
      gsap.fromTo(s, { y: 0, scaleY: 1, opacity: 1 }, { y: -26, scaleY: 0, opacity: 0, duration: .45, ease: "power2.out", onComplete: () => s.remove() });
    }
  }));

  /* ---------- Closing card: a field of dots that ripples out from where you click (anime.js) ---------- */
  const dots = $("#dots");
  if (dots) {
    const last = dots.parentElement;
    let grid = [0, 0];
    const build = () => {
      const r = last.getBoundingClientRect(), gap = 26;
      const cols = Math.ceil(r.width / gap), rows = Math.ceil(r.height / gap);
      if (cols === grid[0] && rows === grid[1]) return;
      grid = [cols, rows];
      dots.style.gridTemplateColumns = `repeat(${cols}, 1fr)`; dots.style.gridTemplateRows = `repeat(${rows}, 1fr)`;
      dots.innerHTML = "<i></i>".repeat(cols * rows);
    };
    build(); addEventListener("resize", build);
    const ripple = from => animate(dots.children, {
      scale: [{ to: 2.2, duration: 260, ease: "outQuad" }, { to: 1, duration: 900, ease: "outElastic(1,.5)" }],
      backgroundColor: [{ to: "#ffb14a", duration: 260 }, { to: "rgba(255,190,150,.35)", duration: 900 }],
      delay: stagger(32, { grid, from }),
    });
    last.addEventListener("click", e => {
      if (e.target.closest("a")) return;
      const r = last.getBoundingClientRect();
      const c = Math.floor((e.clientX - r.left) / r.width * grid[0]), w = Math.floor((e.clientY - r.top) / r.height * grid[1]);
      ripple(w * grid[0] + c);
    });
    let rt = null;
    ScrollTrigger.create({ trigger: last, start: "top 80%", end: "bottom top",
      onToggle: self => { clearInterval(rt); rt = null; if (self.isActive) { ripple("center"); rt = setInterval(() => ripple("center"), 4200); } } });
  }

  /* ---------- Layout settles after fonts and images load ---------- */
  addEventListener("load", () => ScrollTrigger.refresh());
  if (document.fonts) document.fonts.ready.then(() => ScrollTrigger.refresh());
}
