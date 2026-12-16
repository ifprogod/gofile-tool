/* gofile-tool — entrance animations, scroll reveal, header shadow.
   Content stays fully readable without JS: hiding classes are only applied
   once this script runs (.gft-anim on <html>). */
(function () {
  "use strict";
  document.documentElement.classList.add("gft-anim");

  function init() {
    // Staggered card entrance
    var cards = document.querySelectorAll(".grid.cards > li");
    cards.forEach(function (el, i) {
      el.style.animationDelay = Math.min(i * 70, 630) + "ms";
      el.classList.add("gft-in");
    });

    // Scroll reveal for headings, admonitions, tables
    var supportsIO = "IntersectionObserver" in window;
    var targets = document.querySelectorAll(
      ".md-typeset h2, .md-typeset h3, .md-typeset .admonition, .md-typeset table"
    );
    if (supportsIO && targets.length) {
      targets.forEach(function (el) {
        el.classList.add("gft-reveal");
      });
      var io = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            if (entry.isIntersecting) {
              entry.target.classList.add("gft-visible");
              io.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.1, rootMargin: "0px 0px -40px 0px" }
      );
      targets.forEach(function (el) {
        io.observe(el);
      });
    }

    // Header shadow after slight scroll
    var header = document.querySelector(".md-header");
    function onScroll() {
      if (header) {
        header.classList.toggle("gft-scrolled", window.scrollY > 8);
      }
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
