// Where the Download buttons point.
// After the first GitHub release, put "your-name/your-repo" in GITHUB_REPO and publish the site again.
// Windows visitors then get the ready installer (GrabHawk-Setup.exe, made by the GitHub workflow) in one click,
// and the Windows install steps switch to "open it and press Next". Mac and Linux keep the zip with their installer.
const GITHUB_REPO = "GrabHawk/GrabHawk";
const DOWNLOAD_URL = "downloads/GrabHawk.zip";

document.documentElement.classList.add("js");
const ua = navigator.userAgent || "", plat = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "";
const os = /Mac|iPhone|iPad/.test(plat + ua) ? "mac" : /Linux|X11/.test(plat + ua) && !/Android/.test(ua) ? "lin" : /Win/.test(plat + ua) ? "win" : "";
const setup = GITHUB_REPO && /^[\w.-]+\/[\w.-]+$/.test(GITHUB_REPO) ? `https://github.com/${GITHUB_REPO}/releases/latest/download/GrabHawk-Setup.exe` : "";
// Mac and Linux: the app with its installers, attached to the same GitHub release (it does not depend on this site's own files).
const zipRel = setup ? setup.replace("GrabHawk-Setup.exe", "GrabHawk-Mac-Linux.zip") : "";
if (setup) document.documentElement.classList.add("rel");
document.querySelectorAll("[data-dl]").forEach(a => {
  if (setup && (os === "win" || os === "")) { a.href = setup; a.removeAttribute("download"); }
  else if (zipRel) { a.href = zipRel; a.removeAttribute("download"); }
  else { a.href = DOWNLOAD_URL; a.setAttribute("download", ""); }
});

// Sections fade in as they come into view. Without this script everything is simply visible.
const rv = [...document.querySelectorAll(".rv")];
if ("IntersectionObserver" in window) {
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { rootMargin: "0px 0px -8% 0px" });
  rv.forEach(el => io.observe(el));
} else rv.forEach(el => el.classList.add("in"));
// Cards: a soft light follows the pointer.
document.querySelectorAll(".card, .feat, .sty").forEach(c => c.addEventListener("pointermove", e => {
  const r = c.getBoundingClientRect();
  c.style.setProperty("--mx", (e.clientX - r.left) + "px"); c.style.setProperty("--my", (e.clientY - r.top) + "px");
}));

// The header gets a line once the page scrolls.
const hdr = document.getElementById("top");
if (hdr) { const f = () => hdr.classList.toggle("scrolled", scrollY > 8); addEventListener("scroll", f, { passive: true }); f(); }

// The visitor's computer: the install tab opens on it and the main button says it.
if (os) {
  const t = document.getElementById("os-" + os);
  if (t) { t.parentElement.querySelectorAll('[role="tab"]').forEach(x => x.setAttribute("aria-selected", x === t)); }
  const name = { win: "Windows", mac: "Mac", lin: "Linux" }[os];
  document.querySelectorAll("[data-os-label]").forEach(el => { el.textContent = "Download free for " + name; });
}

// Tab lists (tools and feature groups): arrow keys move between tabs. Without this script every panel shows.
document.querySelectorAll('[role="tablist"]:not(.lps)').forEach(list => {
  const tabs = [...list.querySelectorAll('[role="tab"]')];
  const show = (tab, focus) => {
    tabs.forEach(t => {
      const on = t === tab;
      t.setAttribute("aria-selected", on); t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
    });
    if (focus) tab.focus();
  };
  tabs.forEach((t, i) => {
    t.addEventListener("click", () => show(t));
    t.addEventListener("keydown", e => {
      const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (step) { e.preventDefault(); show(tabs[(i + step + tabs.length) % tabs.length], true); }
    });
  });
  show(tabs.find(t => t.getAttribute("aria-selected") === "true") || tabs[0]);
});

// Demo videos load and play only while they are on screen. With reduced motion they stay as still pictures.
const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const vids = [...document.querySelectorAll("video.lazyv")];
if (!still && "IntersectionObserver" in window) {
  const vo = new IntersectionObserver(es => es.forEach(e => {
    const v = e.target;
    if (e.isIntersecting) {
      if (!v.src) v.src = v.dataset.src;
      v.play().catch(() => {});
    } else if (v.src) v.pause();
  }), { threshold: .25 });
  vids.forEach(v => vo.observe(v));
}

// Caption samples: words come in a few at a time and the spoken one lights up, like a real Short.
(() => {
  const caps = [...document.querySelectorAll(".cap[data-text]")];
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  caps.forEach(cap => {
    const words = cap.dataset.text.split(" "), n = +cap.dataset.n || 3, chunks = [];
    for (let i = 0; i < words.length; i += n) chunks.push(words.slice(i, i + n));
    if (still) { cap.textContent = chunks[0].join(" "); return; }
    let c = 0, w = 0, timer = null;
    const show = () => {
      if (w === 0) cap.innerHTML = chunks[c].map(x => `<span>${x}</span>`).join("");
      const sp = cap.children;
      [...sp].forEach((el, k) => { if (k <= w) el.classList.add("in"); el.classList.toggle("on", k === w); });
      w++;
      if (w >= sp.length) { w = 0; c = (c + 1) % chunks.length; timer = setTimeout(show, 620); }
      else timer = setTimeout(show, 330);
    };
    if ("IntersectionObserver" in window) new IntersectionObserver(es => {
      if (es[0].isIntersecting) { if (!timer) show(); } else { clearTimeout(timer); timer = null; }
    }).observe(cap); else show();
  });
})();

// The app's Home screen in the language you press. The words are the app's own.
// It moves through the languages by itself until someone presses one.
(() => {
  const win = document.getElementById("lwin");
  if (!win) return;
  const T = {"en":{"title":"What do you want to do?","sub":"Press one big button to start.","clips":"Cut clips from a long video","video":"Download a video","music":"Save music (MP3)","convert":"Change the file type","subs":"Add subtitles","files":"My files"},"ro":{"title":"Aap kya karna chahte hain?","sub":"Shuru karne ke liye ek bara button dabayein.","clips":"Lambi video se clips kaatein","video":"Video download karein","music":"Music (MP3) save karein","convert":"File ki type badlein","subs":"Subtitles lagayein","files":"Meri files"},"ur":{"title":"آپ کیا کرنا چاہتے ہیں؟","sub":"شروع کرنے کے لیے ایک بڑا بٹن دبائیں۔","clips":"لمبی ویڈیو سے کلپس کاٹیں","video":"ویڈیو ڈاؤن لوڈ کریں","music":"گانا (ایم پی تھری) محفوظ کریں","convert":"فائل کی قسم بدلیں","subs":"سب ٹائٹلز لگائیں","files":"میری فائلیں"},"hi":{"title":"आप क्या करना चाहते हैं?","sub":"शुरू करने के लिए एक बड़ा बटन दबाएँ।","clips":"लंबे वीडियो से क्लिप काटें","video":"वीडियो डाउनलोड करें","music":"संगीत सेव करें (MP3)","convert":"फ़ाइल का प्रकार बदलें","subs":"सबटाइटल जोड़ें","files":"मेरी फ़ाइलें"},"ar":{"title":"ماذا تريد أن تفعل؟","sub":"اضغط زرًا كبيرًا للبدء.","clips":"قص مقاطع من فيديو طويل","video":"تنزيل فيديو","music":"حفظ الموسيقى (MP3)","convert":"تغيير نوع الملف","subs":"إضافة ترجمة نصية","files":"ملفاتي"},"es":{"title":"¿Qué quieres hacer?","sub":"Pulsa un botón grande para empezar.","clips":"Cortar clips de un vídeo largo","video":"Descargar un vídeo","music":"Guardar música (MP3)","convert":"Cambiar el tipo de archivo","subs":"Añadir subtítulos","files":"Mis archivos"},"tr":{"title":"Ne yapmak istiyorsunuz?","sub":"Başlamak için büyük bir düğmeye basın.","clips":"Uzun videodan klip kes","video":"Video indir","music":"Müzik kaydet (MP3)","convert":"Dosya türünü değiştir","subs":"Altyazı ekle","files":"Dosyalarım"},"zh":{"title":"你想做什么？","sub":"按一个大按钮开始。","clips":"从长视频剪出片段","video":"下载视频","music":"保存音乐（MP3）","convert":"更改文件类型","subs":"添加字幕","files":"我的文件"}};
  const RTL = { ur: 1, ar: 1 }, LANG = { ro: "ur-Latn" };
  const body = win.querySelector(".lbody"), pills = [...document.querySelectorAll(".lp[data-l]")];
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let cur = 0, timer = null, auto = true;
  const fill = code => {
    const t = T[code];
    body.setAttribute("dir", RTL[code] ? "rtl" : "ltr"); body.setAttribute("lang", LANG[code] || code);
    body.querySelectorAll("[data-k]").forEach(el => { el.textContent = t[el.dataset.k]; });
  };
  const show = (i, focus) => {
    if (i === cur) return;
    cur = i;
    pills.forEach((p, k) => { p.setAttribute("aria-selected", k === i); p.tabIndex = k === i ? 0 : -1; });
    if (focus) pills[i].focus();
    if (still) { fill(pills[i].dataset.l); return; }
    body.classList.add("swap");
    setTimeout(() => { fill(pills[i].dataset.l); body.classList.remove("swap"); }, 260);
  };
  const stop = () => { auto = false; clearInterval(timer); timer = null; };
  pills.forEach((p, i) => {
    p.addEventListener("click", () => { stop(); show(i); });
    p.addEventListener("keydown", e => {
      const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (step) { e.preventDefault(); stop(); show((cur + step + pills.length) % pills.length, true); }
    });
  });
  if (still || !("IntersectionObserver" in window)) return;
  new IntersectionObserver(es => {
    if (!auto) return;
    if (es[0].isIntersecting) { if (!timer) timer = setInterval(() => show((cur + 1) % pills.length), 2600); }
    else { clearInterval(timer); timer = null; }
  }, { threshold: .35 }).observe(win);
})();

// "Moments found" chart: its script loads only when the card comes into view. Until then the screenshot shows.
(() => {
  const el = document.getElementById("vchart");
  if (!el || !("IntersectionObserver" in window)) return;
  const io = new IntersectionObserver(es => {
    if (!es[0].isIntersecting) return;
    io.disconnect();
    const sc = document.createElement("script"); sc.src = "js/chart.js";
    sc.onload = () => { if (!window.OGChart) return; el.textContent = ""; window.OGChart.draw(el, matchMedia("(prefers-reduced-motion: reduce)").matches); };
    document.head.appendChild(sc);
  }, { rootMargin: "200px" });
  io.observe(el);
})();

// The caption looks: the same looks as in the app (SB_LOOKS in app/ui.html), drawn with the visitor's own words.
(() => {
  const box = document.getElementById("looks"), inp = document.getElementById("lk_text"); if (!box || !inp) return;
  const L = [   // name, how it moves, font, colour, highlight, effect, effect colour, capitals, background
    ["Yellow punch", "hl", "Montserrat Black", "#fff", "#ffd400", "outline", "#000", 1, "linear-gradient(150deg,#3a1608,#b0410f)"],
    ["Word box", "box", "Poppins ExtraBold", "#fff", "#f2541b", "outline", "#000", 1, "linear-gradient(150deg,#0b1a2e,#1f5f9e)"],
    ["Green hit", "hl", "Anton", "#fff", "#3dff6e", "outline", "#000", 1, "linear-gradient(150deg,#15102b,#4a2a86)"],
    ["Neon pink", "hl", "Fredoka Bold", "#fff", "#ffb8f4", "glow", "#ff2bd6", 0, "linear-gradient(150deg,#0a0a12,#2a1038)"],
    ["Big 3D", "hl", "Archivo Black", "#fff", "#ffd400", "shadow", "#f2541b", 1, "linear-gradient(150deg,#0d2620,#1b6b55)"],
    ["Blue box", "box", "Rubik ExtraBold", "#fff", "#2f6bff", "outline", "#000", 0, "linear-gradient(150deg,#2b1c0d,#8a5a22)"],
    ["Neon blue", "show", "Bebas Neue", "#fff", "#a8ecff", "glow", "#0094ff", 1, "linear-gradient(150deg,#06101c,#0d2f57)"],
    ["Comic", "hl", "Bangers", "#fff", "#ff4d4d", "shadow", "#000", 1, "linear-gradient(150deg,#1d4a7a,#59a6dd)"],
    ["Bubble", "hl", "Luckiest Guy", "#fff", "#5ce1ff", "shadow", "#5a2bff", 1, "linear-gradient(150deg,#3b1450,#a03aa8)"],
    ["White bar", "line", "Rubik ExtraBold", "#111", "#111", "bar", "#fff", 0, "linear-gradient(150deg,#26303a,#5b7186)"],
    ["Marker", "show", "Permanent Marker", "#fff", "#ffe600", "outline", "#000", 0, "linear-gradient(150deg,#10261a,#2d7a4c)"],
    ["Karaoke", "sing", "Rubik ExtraBold", "#fff", "#22e3b0", "outline", "#000", 0, "linear-gradient(150deg,#2a0d14,#8e2440)"]];
  const cards = L.map(l => { const f = document.createElement("figure"), p = document.createElement("p"), c = document.createElement("figcaption");
    f.className = "lk"; f.style.setProperty("--bg0", l[8]); c.textContent = l[0]; f.append(p, c); box.append(f);
    const e = l[5], col = l[6], o = e === "outline" ? ".14em" : e === "shadow" ? ".1em" : "0";
    p.style.cssText = `font-family:"LK ${l[2]}",sans-serif;color:${l[3]};text-transform:${l[7] ? "uppercase" : "none"};-webkit-text-stroke:${o} #000;paint-order:stroke fill;text-shadow:${e === "glow" ? `0 0 .12em ${col},0 0 .3em ${col},0 0 .55em ${col}` : e === "shadow" ? `.09em .09em 0 ${col},.06em .06em 0 ${col},.03em .03em 0 ${col}` : "none"}${e === "bar" ? `;background:${col};padding:.14em .4em;border-radius:.1em` : ""}`;
    return p; });
  let words = [], at = 0;
  const paint = () => cards.forEach((p, k) => { const [, how, , base, hi] = L[k];
    [...p.children].forEach((b, i) => { const now = i === at, said = i < at, s = b.style;
      s.color = now && (how === "hl" || how === "show" || how === "sing") || said && how === "sing" ? hi : base;
      s.background = now && how === "box" ? hi : ""; s.boxShadow = now && how === "box" ? `0 0 0 .1em ${hi}` : "";
      s.transform = now && how === "hl" ? "scale(1.09)" : ""; s.opacity = how === "show" && i > at ? 0 : 1; }); });
  const set = () => { words = (inp.value.trim() || "Your words here").split(/\s+/).slice(0, 8); at = 0;
    cards.forEach(p => { p.textContent = ""; words.forEach((w, i) => { const b = document.createElement("b"); b.textContent = w; if (i) p.append(" "); p.append(b); }); }); paint(); };
  inp.addEventListener("input", set); inp.addEventListener("focus", () => inp.select()); set();
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { at = Math.min(1, words.length - 1); paint(); return; }
  let timer = 0;
  new IntersectionObserver(es => { clearInterval(timer); if (es[0].isIntersecting) timer = setInterval(() => { at = (at + 1) % (words.length + 1); paint(); }, 420); }).observe(box);
})();
