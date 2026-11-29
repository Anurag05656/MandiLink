/* Best Market Finder autocomplete. No frameworks, no build step, no API key. */
(function () {
  document.addEventListener("alpine:init", function () {
    Alpine.data("compareForm", function (initial) {
      return {
        query: initial.name || "",
        slug: initial.slug || "",

        selectSuggestion(name, slug) {
          this.query = name;
          this.slug = slug;
          const list = document.getElementById("compare-suggestions");
          if (list) list.innerHTML = "";
        },

        clearCommodity() {
          this.query = "";
          this.slug = "";
          const input = document.getElementById("id_commodity_query");
          const list = document.getElementById("compare-suggestions");
          if (list) list.innerHTML = "";
          if (input) input.focus();
        },

        onQueryInput() {
          // A typed-but-unselected crop must not silently reuse a stale slug.
          this.slug = "";
        },
      };
    });
  });

  // HTMX swaps in the suggestion list and the result cards; Alpine needs a nudge.
  document.body.addEventListener("htmx:afterSwap", function (event) {
    if (window.Alpine) window.Alpine.initTree(event.detail.target);
  });
})();
