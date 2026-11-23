// Small DOM helpers. Text always goes in with textContent, never as HTML: event fields come
// from the nodes and are shown as they are.

const SVG_NS = "http://www.w3.org/2000/svg";

function apply(el, attrs) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.setAttribute("class", v);
    else if (k === "text") el.textContent = v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  return el;
}

function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** h("div", {class: "x"}, child, "text", [more]) */
export function h(tag, attrs, ...children) {
  return append(apply(document.createElement(tag), attrs), children);
}

export function s(tag, attrs, ...children) {
  return append(apply(document.createElementNS(SVG_NS, tag), attrs), children);
}

export function setText(el, text) {
  const t = text === null || text === undefined ? "" : String(text);
  if (el.textContent !== t) el.textContent = t;
}

/** Replace the element's class list with base plus the truthy keys of `on`. */
export function setClass(el, base, on = {}) {
  const want = [base, ...Object.entries(on).filter(([, v]) => v).map(([k]) => k)]
    .filter(Boolean)
    .join(" ");
  if (el.getAttribute("class") !== want) el.setAttribute("class", want);
}

export function setAttr(el, name, value) {
  if (value === null || value === undefined || value === false) {
    if (el.hasAttribute(name)) el.removeAttribute(name);
  } else if (el.getAttribute(name) !== String(value)) {
    el.setAttribute(name, String(value));
  }
}

export function clear(el) {
  while (el.firstChild) el.firstChild.remove();
}

/**
 * Keyed list: reuse the child element for each key, so focus and transitions survive
 * updates. make(item) builds a new element; update(el, item) brings it up to date.
 */
export function list(parent, items, keyOf, make, update) {
  const old = new Map();
  for (const el of parent.children) old.set(el.dataset.key, el);
  let prev = null;
  items.forEach((item, i) => {
    const key = String(keyOf(item, i));
    let el = old.get(key);
    if (el) old.delete(key);
    else {
      el = make(item, i);
      el.dataset.key = key;
    }
    update(el, item, i);
    const want = prev ? prev.nextSibling : parent.firstChild;
    if (el !== want) parent.insertBefore(el, want);
    prev = el;
  });
  for (const el of old.values()) el.remove();
}

export const ICON = {
  check: "M4.5 10.5l3.5 3.5 7.5-8",
  cross: "M6 6l8 8M14 6l-8 8",
};

/** The 22 px check/cross box used for processes and checks. */
export function box(kind) {
  const path = s("path", { d: kind === "ok" ? ICON.check : kind === "bad" ? ICON.cross : "" });
  return h("span", { class: `box ${kind || ""}`, "aria-hidden": "true" }, s("svg", { viewBox: "0 0 20 20" }, path));
}

export function setBox(el, kind) {
  setClass(el, "box", { ok: kind === "ok", bad: kind === "bad", wait: kind === "wait" });
  const d = kind === "ok" ? ICON.check : kind === "bad" ? ICON.cross : "";
  const path = el.querySelector("path");
  if (path && path.getAttribute("d") !== d) path.setAttribute("d", d);
}
