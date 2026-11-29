/* Listing-form autocomplete. No frameworks, no build step, no API key. */
(function () {
  document.addEventListener("alpine:init", function () {
    Alpine.data("listingForm", function (initial) {
      return {
        query: initial.name || "",
        slug: initial.slug || "",

        selectSuggestion(name, slug) {
          this.query = name;
          this.slug = slug;
          const list = document.getElementById("commodity-suggestions");
          if (list) list.innerHTML = "";
          document.body.dispatchEvent(new Event("commodity-changed", { bubbles: true }));
        },

        selectSuggestionFromEvent(event) {
          const button = event.currentTarget;
          this.selectSuggestion(button.dataset.name || "", button.dataset.slug || "");
        },

        clearCommodity() {
          this.query = "";
          this.slug = "";
          const input = document.getElementById("id_commodity_query");
          const list = document.getElementById("commodity-suggestions");
          if (list) list.innerHTML = "";
          document.body.dispatchEvent(new Event("commodity-changed", { bubbles: true }));
          if (input) input.focus();
        },

        onQueryInput() {
          // A typed-but-unselected crop must not silently reuse a stale slug.
          this.slug = "";
          document.body.dispatchEvent(new Event("commodity-changed", { bubbles: true }));
        },
      };
    });
  });

  // HTMX swaps in the suggestion list and reference hint; Alpine needs a nudge.
  document.body.addEventListener("htmx:afterSwap", function (event) {
    if (window.Alpine) window.Alpine.initTree(event.detail.target);
  });
})();
