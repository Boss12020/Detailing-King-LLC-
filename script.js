/* Detailing King LLC — interactions */
(function () {
  "use strict";

  var nav = document.querySelector(".nav");
  var toggle = document.getElementById("nav-toggle");
  var links = document.getElementById("nav-links");
  var mobileQuery = window.matchMedia("(max-width: 860px)");

  /* ---------- Mobile menu ---------- */
  function setMenu(open) {
    links.classList.toggle("is-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    document.body.classList.toggle("menu-open", open);
  }
  toggle.addEventListener("click", function () {
    setMenu(!links.classList.contains("is-open"));
  });
  links.querySelectorAll("a").forEach(function (a) {
    a.addEventListener("click", function () { setMenu(false); });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && links.classList.contains("is-open")) {
      setMenu(false);
      toggle.focus();
    }
  });
  document.addEventListener("click", function (e) {
    if (links.classList.contains("is-open") && !nav.contains(e.target)) setMenu(false);
  });
  var onBreakpoint = function (e) { if (!e.matches) setMenu(false); };
  if (mobileQuery.addEventListener) mobileQuery.addEventListener("change", onBreakpoint);
  else if (mobileQuery.addListener) mobileQuery.addListener(onBreakpoint);

  /* ---------- Smooth anchor scrolling ---------- */
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.querySelectorAll('a[href^="#"]').forEach(function (a) {
    a.addEventListener("click", function (e) {
      var id = a.getAttribute("href");
      if (id.length < 2 && id !== "#") return;
      var target = id === "#" || id === "#top" ? document.body : document.querySelector(id);
      if (!target) return;
      e.preventDefault();
      var top = id === "#top" || id === "#" ? 0
        : target.getBoundingClientRect().top + window.pageYOffset - nav.offsetHeight - 12;
      window.scrollTo({ top: top, behavior: reduceMotion ? "auto" : "smooth" });
      if (history.replaceState) history.replaceState(null, "", id === "#top" ? location.pathname : id);
    });
  });

  /* ---------- Nav shadow on scroll + active link ---------- */
  var sections = ["services", "packages", "reviews", "book"].map(function (id) {
    return document.getElementById(id);
  });
  var navLinks = links.querySelectorAll("a:not(.btn)");
  function onScroll() {
    nav.classList.toggle("is-scrolled", window.pageYOffset > 10);
    var pos = window.pageYOffset + nav.offsetHeight + window.innerHeight * 0.3;
    var current = "";
    sections.forEach(function (s) { if (s && s.offsetTop <= pos) current = s.id; });
    if (window.innerHeight + window.pageYOffset >= document.documentElement.scrollHeight - 4) current = "book";
    navLinks.forEach(function (l) {
      l.classList.toggle("is-active", l.getAttribute("href") === "#" + current);
    });
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  /* ---------- Scroll reveal ---------- */
  var reveals = document.querySelectorAll(".reveal");
  // Stagger siblings inside grids
  document.querySelectorAll(".services, .packages, .gallery, .reviews, .hero__content").forEach(function (group) {
    group.querySelectorAll(":scope > .reveal").forEach(function (el, i) {
      el.style.setProperty("--delay", (i * 0.1) + "s");
    });
  });
  if ("IntersectionObserver" in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
    reveals.forEach(function (el) { io.observe(el); });
  } else {
    reveals.forEach(function (el) { el.classList.add("is-visible"); });
  }

  /* ---------- Booking form helpers ---------- */
  var pkgSelect = document.getElementById("package");
  document.querySelectorAll("[data-package]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (pkgSelect) pkgSelect.value = btn.getAttribute("data-package");
    });
  });

  var dateInput = document.getElementById("date");
  if (dateInput) {
    var d = new Date();
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    dateInput.min = d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
  }

  /* ---------- Gallery lightbox ---------- */
  var lightbox = document.getElementById("lightbox");
  if (lightbox) {
    var lbImg = lightbox.querySelector(".lightbox__img");
    var lbClose = lightbox.querySelector(".lightbox__close");
    var lastTrigger = null;
    var openLightbox = function (btn) {
      var img = btn.querySelector("img");
      lbImg.src = btn.getAttribute("data-full");
      lbImg.alt = img ? img.alt : "";
      lastTrigger = btn;
      lightbox.hidden = false;
      document.body.style.overflow = "hidden";
      requestAnimationFrame(function () { lightbox.classList.add("is-open"); });
      lbClose.focus();
    };
    var closeLightbox = function () {
      lightbox.classList.remove("is-open");
      document.body.style.overflow = "";
      setTimeout(function () { lightbox.hidden = true; }, 300);
      if (lastTrigger) lastTrigger.focus();
    };
    document.querySelectorAll(".gallery__btn").forEach(function (btn) {
      btn.addEventListener("click", function () { openLightbox(btn); });
    });
    lightbox.addEventListener("click", closeLightbox);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !lightbox.hidden) closeLightbox();
    });
  }

  var year = document.getElementById("year");
  if (year) year.textContent = new Date().getFullYear();
})();
