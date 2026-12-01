(() => {
  const grid = document.querySelector("#product-grid");
  const cards = Array.from(grid.querySelectorAll(".product-card"));
  const filters = Array.from(document.querySelectorAll(".filter-button"));
  const search = document.querySelector("#product-search");
  const sort = document.querySelector("#sort-products");
  const resultCount = document.querySelector("#results-count");
  const emptyState = document.querySelector("#empty-state");
  const drawer = document.querySelector(".cart-drawer");
  const backdrop = document.querySelector(".drawer-backdrop");
  const cartItems = document.querySelector(".cart-items");
  const cartEmpty = document.querySelector(".cart-empty");
  const drawerFooter = document.querySelector(".drawer-footer");
  const cartCount = document.querySelector(".cart-count");
  const drawerCount = document.querySelector(".drawer-count");
  const subtotal = document.querySelector(".cart-subtotal");
  const toast = document.querySelector(".toast");
  const cart = new Map();
  let activeCategory = "all";
  let toastTimer;

  const money = (amount) => `$${amount.toFixed(2)}`;

  function updateCatalog() {
    const query = search.value.trim().toLowerCase();
    const visible = cards.filter((card) => {
      const matchesCategory = activeCategory === "all" || card.dataset.category === activeCategory;
      const matchesSearch = card.dataset.name.toLowerCase().includes(query)
        || card.dataset.category.toLowerCase().includes(query);
      card.hidden = !(matchesCategory && matchesSearch);
      return !card.hidden;
    });

    visible.sort((a, b) => {
      if (sort.value === "price-low") return Number(a.dataset.price) - Number(b.dataset.price);
      if (sort.value === "price-high") return Number(b.dataset.price) - Number(a.dataset.price);
      if (sort.value === "name") return a.dataset.name.localeCompare(b.dataset.name);
      return cards.indexOf(a) - cards.indexOf(b);
    }).forEach((card) => grid.append(card));

    resultCount.textContent = `Showing ${visible.length} ${visible.length === 1 ? "considered piece" : "considered pieces"}`;
    emptyState.hidden = visible.length > 0;
  }

  function showToast(message) {
    toast.textContent = message;
    toast.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("is-visible"), 2400);
  }

  function renderCart() {
    cartItems.replaceChildren();
    let totalItems = 0;
    let totalPrice = 0;

    cart.forEach((item, id) => {
      totalItems += item.quantity;
      totalPrice += item.price * item.quantity;

      const row = document.createElement("article");
      row.className = "cart-item";
      const image = document.createElement("img");
      image.src = item.image;
      image.alt = "";

      const info = document.createElement("div");
      info.className = "cart-item-info";
      const name = document.createElement("strong");
      name.textContent = item.name;
      const price = document.createElement("span");
      price.textContent = money(item.price);
      const quantity = document.createElement("div");
      quantity.className = "quantity-control";

      const decrease = document.createElement("button");
      decrease.type = "button";
      decrease.textContent = "−";
      decrease.setAttribute("aria-label", `Remove one ${item.name}`);
      decrease.addEventListener("click", () => changeQuantity(id, -1));
      const count = document.createElement("span");
      count.textContent = item.quantity;
      const increase = document.createElement("button");
      increase.type = "button";
      increase.textContent = "+";
      increase.setAttribute("aria-label", `Add one ${item.name}`);
      increase.addEventListener("click", () => changeQuantity(id, 1));
      quantity.append(decrease, count, increase);
      info.append(name, price, quantity);

      const end = document.createElement("div");
      end.className = "cart-item-end";
      const lineTotal = document.createElement("strong");
      lineTotal.textContent = money(item.price * item.quantity);
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "remove-item";
      remove.textContent = "Remove";
      remove.addEventListener("click", () => {
        cart.delete(id);
        renderCart();
      });
      end.append(lineTotal, remove);
      row.append(image, info, end);
      cartItems.append(row);
    });

    cartCount.textContent = totalItems;
    drawerCount.textContent = `(${totalItems})`;
    subtotal.textContent = money(totalPrice);
    const isEmpty = totalItems === 0;
    cartEmpty.hidden = !isEmpty;
    drawerFooter.hidden = isEmpty;
  }

  function changeQuantity(id, change) {
    const item = cart.get(id);
    if (!item) return;
    item.quantity += change;
    if (item.quantity <= 0) cart.delete(id);
    renderCart();
  }

  function setDrawerOpen(open) {
    drawer.classList.toggle("is-open", open);
    drawer.setAttribute("aria-hidden", String(!open));
    backdrop.hidden = !open;
    document.body.classList.toggle("drawer-open", open);
    if (open) drawer.querySelector(".drawer-close").focus();
  }

  filters.forEach((button) => {
    button.addEventListener("click", () => {
      activeCategory = button.dataset.filter;
      filters.forEach((filter) => filter.classList.toggle("is-active", filter === button));
      updateCatalog();
    });
  });

  document.querySelectorAll("[data-nav-category]").forEach((link) => {
    link.addEventListener("click", () => {
      activeCategory = link.dataset.navCategory;
      filters.forEach((filter) => filter.classList.toggle("is-active", filter.dataset.filter === activeCategory));
      updateCatalog();
    });
  });

  search.addEventListener("input", updateCatalog);
  sort.addEventListener("change", updateCatalog);

  document.querySelectorAll(".quick-add").forEach((button) => {
    button.addEventListener("click", () => {
      const id = button.dataset.id;
      const existing = cart.get(id);
      if (existing) existing.quantity += 1;
      else {
        cart.set(id, {
          name: button.dataset.name,
          price: Number(button.dataset.price),
          image: button.dataset.image,
          quantity: 1,
        });
      }
      renderCart();
      showToast(`${button.dataset.name} added to your bag`);
    });
  });

  document.querySelectorAll(".wish-button").forEach((button) => {
    button.addEventListener("click", () => {
      const wished = button.getAttribute("aria-pressed") !== "true";
      button.setAttribute("aria-pressed", String(wished));
      button.classList.toggle("is-wished", wished);
      button.textContent = wished ? "♥" : "♡";
      showToast(wished ? "Saved to your favorites" : "Removed from your favorites");
    });
  });

  document.querySelector(".cart-trigger").addEventListener("click", () => setDrawerOpen(true));
  document.querySelector(".drawer-close").addEventListener("click", () => setDrawerOpen(false));
  document.querySelector(".continue-shopping").addEventListener("click", () => setDrawerOpen(false));
  backdrop.addEventListener("click", () => setDrawerOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && drawer.classList.contains("is-open")) setDrawerOpen(false);
  });

  document.querySelector(".menu-toggle").addEventListener("click", (event) => {
    const button = event.currentTarget;
    const nav = document.querySelector(".main-nav");
    const open = button.getAttribute("aria-expanded") !== "true";
    button.setAttribute("aria-expanded", String(open));
    nav.classList.toggle("is-open", open);
  });

  document.querySelectorAll(".main-nav a").forEach((link) => {
    link.addEventListener("click", () => {
      document.querySelector(".main-nav").classList.remove("is-open");
      document.querySelector(".menu-toggle").setAttribute("aria-expanded", "false");
    });
  });

  document.querySelector("#newsletter-form").addEventListener("submit", (event) => {
    event.preventDefault();
    showToast("You're on the list. Welcome to Forma!");
    event.currentTarget.reset();
  });

  document.querySelector(".checkout-button").addEventListener("click", () => {
    showToast("Checkout will be available soon.");
  });

  renderCart();
})();
