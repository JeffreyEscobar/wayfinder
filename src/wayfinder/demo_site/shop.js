// Tiny storefront used as a deterministic test bed for the browser agent.
const PRODUCTS = [
  { id: "trail-x", name: "Trail Runner X", category: "Footwear", price: 129, sizes: [8, 9, 10, 11] },
  { id: "city-walk", name: "City Walker", category: "Footwear", price: 89, sizes: [7, 8, 9, 10] },
  { id: "summit-pack", name: "Summit Pack 30L", category: "Outdoor", price: 74 },
  { id: "camp-stove", name: "Ember Camp Stove", category: "Outdoor", price: 59 },
  { id: "headlamp", name: "Beam 400 Headlamp", category: "Outdoor", price: 35 },
  { id: "earbuds", name: "Pulse Earbuds", category: "Electronics", price: 99 },
  { id: "power-bank", name: "Volt 20k Power Bank", category: "Electronics", price: 45 },
];
const $ = (s) => document.querySelector(s);
const params = new URLSearchParams(location.search);
const cart = () => JSON.parse(localStorage.getItem("cart") || "[]");
const saveCart = (c) => localStorage.setItem("cart", JSON.stringify(c));
const money = (n) => "$" + n.toFixed(2);

function cookieBanner() {
  if (localStorage.getItem("cookies")) return;
  const b = document.createElement("div");
  b.id = "cookie-banner";
  b.innerHTML = '<p>We use cookies to improve your experience.</p>' +
    '<button id="accept-cookies">Accept all</button> <button id="reject-cookies">Reject</button>';
  b.style.cssText = "position:fixed;inset:auto 0 0 0;background:#222;color:#fff;padding:24px;z-index:10";
  document.body.appendChild(b);
  const close = () => { localStorage.setItem("cookies", "1"); b.remove(); };
  $("#accept-cookies").onclick = close;
  $("#reject-cookies").onclick = close;
  // The overlay blocks clicks on the page until it is dismissed.
  const shield = document.createElement("div");
  shield.style.cssText = "position:fixed;inset:0;z-index:9";
  shield.id = "cookie-shield";
  document.body.appendChild(shield);
  b.addEventListener("click", () => setTimeout(() => { if (!document.getElementById("cookie-banner")) shield.remove(); }, 0));
}

function renderProducts() {
  const q = (params.get("q") || "").toLowerCase();
  const cat = params.get("category") || "";
  const list = PRODUCTS.filter((p) => (!q || p.name.toLowerCase().includes(q)) && (!cat || p.category === cat));
  $("#results").innerHTML = list.length
    ? list.map((p) => `<li><a href="product.html?id=${p.id}">${p.name}</a> <span>${p.category}</span> <b>${money(p.price)}</b></li>`).join("")
    : "<li>No products match your search.</li>";
}

function renderProduct() {
  const p = PRODUCTS.find((x) => x.id === params.get("id"));
  if (!p) { $("#product").textContent = "Product not found."; return; }
  document.title = p.name + " | Northwind Outfitters";
  $("#name").textContent = p.name;
  $("#price").textContent = money(p.price);
  $("#category").textContent = p.category;
  if (p.sizes) {
    $("#size-row").hidden = false;
    $("#size").innerHTML = '<option value="">Choose a size</option>' + p.sizes.map((s) => `<option value="${s}">${s}</option>`).join("");
  }
  $("#add").onclick = () => {
    const qty = parseInt($("#qty").value, 10);
    const size = p.sizes ? $("#size").value : null;
    if (p.sizes && !size) { $("#msg").textContent = "Please choose a size first."; return; }
    if (!(qty >= 1 && qty <= 5)) { $("#msg").textContent = "Quantity must be between 1 and 5."; return; }
    const c = cart(); c.push({ id: p.id, name: p.name, price: p.price, qty, size }); saveCart(c);
    $("#msg").innerHTML = `Added to cart. <a href="cart.html">View cart (${c.length})</a>`;
  };
}

function renderCart() {
  const c = cart();
  if (!c.length) { $("#items").innerHTML = "<li>Your cart is empty.</li>"; $("#to-checkout").hidden = true; return; }
  $("#items").innerHTML = c.map((i, n) => `<li>${i.name}${i.size ? " (size " + i.size + ")" : ""} x ${i.qty} = ${money(i.price * i.qty)} <button data-remove="${n}">Remove</button></li>`).join("");
  document.querySelectorAll("[data-remove]").forEach((b) => b.onclick = () => { const x = cart(); x.splice(+b.dataset.remove, 1); saveCart(x); renderCart(); });
  $("#total").textContent = money(c.reduce((s, i) => s + i.price * i.qty, 0));
}

function renderCheckout() {
  $("#checkout-form").onsubmit = (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    for (const k of ["name", "email", "address", "shipping"]) {
      if (!f.get(k)) { $("#form-error").textContent = `Missing field: ${k}`; return; }
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.get("email"))) { $("#form-error").textContent = "Enter a valid email."; return; }
    const order = { number: "ORD-" + (1000 + cart().length * 7 + f.get("name").length), items: cart(),
      name: f.get("name"), email: f.get("email"), address: f.get("address"), shipping: f.get("shipping") };
    localStorage.setItem("lastOrder", JSON.stringify(order));
    saveCart([]);
    location.href = "confirmation.html";
  };
}

function renderConfirmation() {
  const o = JSON.parse(localStorage.getItem("lastOrder") || "null");
  if (!o) { $("#order").textContent = "No order found."; return; }
  $("#order").innerHTML = `<h2>Order ${o.number} confirmed</h2><p>Ship to ${o.name}, ${o.address} (${o.email})</p>` +
    `<p>Shipping: ${o.shipping}</p><ul>` + o.items.map((i) => `<li>${i.name}${i.size ? " size " + i.size : ""}, Qty: ${i.qty}</li>`).join("") + "</ul>";
}

document.addEventListener("DOMContentLoaded", () => {
  cookieBanner();
  const page = document.body.dataset.page;
  ({ products: renderProducts, product: renderProduct, cart: renderCart, checkout: renderCheckout, confirmation: renderConfirmation }[page] || (() => {}))();
});
