"use strict";

const $ = (selector) => document.querySelector(selector);
const KEY = "combinai_api_key";
const files = { add: null, match: null };
let busy = false;

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function showStatus(message, loading = false) {
  const status = $("#status");
  status.textContent = message;
  status.classList.toggle("loading", loading);
  status.hidden = !message;
  if (message) status.scrollIntoView({ block: "nearest" });
}

function readKey() {
  try { return localStorage.getItem(KEY) || ""; } catch { return ""; }
}

function askKey() {
  if ($("#key-dialog").open) return;
  $("#key-input").value = readKey();
  $("#key-dialog").returnValue = "";
  $("#key-dialog").showModal();
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, { ...options, headers: { "X-API-Key": readKey() } });
  } catch {
    throw new Error("Sem conexão com o servidor. Verifique a rede e tente de novo.");
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (response.status === 401) askKey();
  if (!response.ok) {
    throw new Error(data.erro === "peca_nao_identificada"
      ? "Não identifiquei uma peça na foto. Tente outra com mais luz."
      : data.erro || `Erro ${response.status}.`);
  }
  return data;
}

async function run(message, task) {
  if (busy) return showStatus("Aguarde a análise terminar.", true);
  busy = true;
  showStatus(message, true);
  try {
    await task();
    showStatus("");
  } catch (error) {
    showStatus(error.message);
  } finally {
    busy = false;
  }
}

function piece(item, onDelete) {
  const image = item.image_url
    ? el("img", { src: item.image_url, alt: item.nome_curto, loading: "lazy" })
    : el("div", { className: "no-image" });
  const caption = el("figcaption", {}, item.nome_curto,
    el("small", {}, (item.cores_principais || []).join(", ")));
  if (onDelete) caption.append(el("button", { className: "link", textContent: "Excluir", onclick: onDelete }));
  return el("figure", { className: "piece" }, image, caption);
}

async function fetchWardrobe() {
  const categoria = $("#filter").value;
  const items = await api(`/api/wardrobe/items${categoria ? `?categoria=${categoria}` : ""}`);
  $("#items").replaceChildren(...items.map((item) => piece(item, () => remove(item))));
  if (!items.length) $("#items").append(el("p", {}, "Nenhuma peça aqui ainda. Toque em Adicionar Peça."));
}

const loadWardrobe = () => run("Carregando peças...", fetchWardrobe);

function remove(item) {
  if (!confirm(`Excluir "${item.nome_curto}"?`)) return;
  run("Excluindo...", async () => {
    await api(`/api/wardrobe/items/${encodeURIComponent(item.id)}`, { method: "DELETE" });
    await fetchWardrobe();
  });
}

// Reduz a foto no celular para economizar dados; se falhar, envia a original.
async function shrink(file) {
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
    const canvas = el("canvas", { width: bitmap.width * scale, height: bitmap.height * scale });
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
    return blob || file;
  } catch {
    return file;
  }
}

function form(kind) {
  return shrink(files[kind]).then((blob) => {
    const data = new FormData();
    data.append("image", blob, "foto.jpg");
    return data;
  });
}

document.querySelectorAll("[data-picker]").forEach((picker) => {
  const kind = picker.dataset.picker;
  const preview = picker.querySelector("img");
  picker.querySelectorAll("input").forEach((input) => input.addEventListener("change", () => {
    if (!input.files[0]) return;
    files[kind] = input.files[0];
    input.value = "";
    URL.revokeObjectURL(preview.src);
    preview.src = URL.createObjectURL(files[kind]);
    preview.hidden = false;
    $(`#${kind}-button`).disabled = false;
    $(kind === "add" ? "#add-result" : "#looks").replaceChildren();
  }));
});

$("#add-button").addEventListener("click", () => run("A IA está analisando a peça...", async () => {
  const item = await api("/api/wardrobe/items", { method: "POST", body: await form("add") });
  $("#add-result").replaceChildren(piece(item));
  // Evita salvar a mesma foto duas vezes.
  files.add = null;
  $("#add-button").disabled = true;
  $('[data-picker="add"] img').hidden = true;
}));

$("#match-button").addEventListener("click", () => run("Montando seus looks...", async () => {
  $("#looks").replaceChildren();
  const body = await form("match");
  body.append("ocasiao", $("#occasion").value);
  renderMatch(await api("/api/match", { method: "POST", body }));
}));

function renderMatch(data) {
  const box = $("#looks");
  if (data.tipo === "fallback") {
    const list = (values) => el("ul", {}, ...values.map((value) => el("li", {}, value)));
    box.replaceChildren(
      el("p", {}, data.aviso),
      el("h3", {}, "Cores que combinam"), list(data.sugestoes_cores),
      el("h3", {}, "Peças para cadastrar"), list(data.sugestoes_pecas));
    return;
  }
  box.replaceChildren(
    el("p", {}, data.peca_alvo_resumo),
    ...data.looks.map((look) => el("article", { className: "look" },
      el("h3", {}, look.titulo),
      el("div", { className: "grid" }, ...look.itens.map((item) => piece(item))),
      el("p", {}, look.explicacao))));
}

document.querySelectorAll("nav button").forEach((button) => button.addEventListener("click", () => {
  document.querySelectorAll("nav button").forEach((other) => {
    other.removeAttribute("aria-current");
    $(`#tab-${other.dataset.tab}`).hidden = other !== button;
  });
  button.setAttribute("aria-current", "page");
  if (!busy) {
    showStatus("");
    if (button.dataset.tab === "wardrobe") loadWardrobe();
  }
}));

$("#filter").addEventListener("change", loadWardrobe);
$("#key-button").addEventListener("click", askKey);
$("#key-dialog").addEventListener("close", () => {
  if ($("#key-dialog").returnValue !== "save") return;
  try { localStorage.setItem(KEY, $("#key-input").value.trim()); }
  catch { showStatus("O navegador bloqueou o armazenamento da chave."); return; }
  loadWardrobe();
});

if (readKey()) loadWardrobe(); else askKey();
