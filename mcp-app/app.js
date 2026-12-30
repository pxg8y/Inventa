import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

const app = new App({ name: "Inventa", version: "1.0.0" }, {});

let currentPayload = null;
let activeTab = "specs";

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "className") node.className = String(v);
    else if (k === "text") node.textContent = String(v);
    else if (k.startsWith("on") && typeof v === "function") {
      node.addEventListener(k.slice(2).toLowerCase(), v);
    } else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, String(v));
  }
  for (const c of children) {
    if (c === null || c === undefined) continue;
    if (typeof c === "string" || typeof c === "number") {
      node.appendChild(document.createTextNode(String(c)));
    } else {
      node.appendChild(c);
    }
  }
  return node;
}

function root() {
  return document.getElementById("mcpAppRoot");
}

function renderLoading() {
  root().replaceChildren(
    el("div", { className: "card" }, [
      el("div", { className: "muted", text: "Loading Inventa Component Library…" }),
    ])
  );
}

async function fetchExplorerState(query = "", selectedMpn = "") {
  try {
    const res = await app.callServerTool({
      name: "app_get_explorer_state",
      arguments: { query, selected_mpn: selectedMpn },
    });
    if (res && res.structuredContent) {
      currentPayload = res.structuredContent;
      renderView(currentPayload);
    }
  } catch (err) {
    root().replaceChildren(
      el("div", { className: "card err", text: `Inventa RPC error: ${err.message || err}` })
    );
  }
}

async function loadPagePreview(docId, pageNum, targetImg, statusNode) {
  statusNode.textContent = `Rendering page ${pageNum}…`;
  try {
    const res = await app.callServerTool({
      name: "app_render_page_preview",
      arguments: { document_id: docId, page_number: pageNum, dpi: 120 },
    });
    const sc = res && res.structuredContent;
    if (sc && sc.data_url) {
      targetImg.src = sc.data_url;
      targetImg.hidden = false;
      statusNode.textContent = `Page ${sc.page_number} / ${sc.page_count} (${sc.width_px}×${sc.height_px}px)`;
    }
  } catch (err) {
    statusNode.textContent = `Preview unavailable: ${err.message || err}`;
  }
}

function renderComparison(data) {
  const mpns = (data.components || []).map((c) => c.mpn);
  const head = [el("th", { text: "Parameter" })].concat(
    mpns.map((m) => el("th", { text: m }))
  );
  const rows = (data.spec_matrix || []).map((r) =>
    el(
      "tr",
      {},
      [el("td", {}, [el("strong", { text: r.display_name })])].concat(
        mpns.map((m) => el("td", { className: "mono", text: r.values[m] || "—" }))
      )
    )
  );
  root().replaceChildren(
    el("div", { className: "card" }, [
      el("h2", { className: "title", text: `Comparison: ${mpns.join(" vs. ")}` }),
      el("div", { className: "table-scroll" }, [
        el("table", {}, [el("thead", {}, [el("tr", {}, head)]), el("tbody", {}, rows)]),
      ]),
    ])
  );
}

function renderDossierBlock(comp) {
  const caps = app.getHostCapabilities() || {};
  const actionRow = el("div", { className: "toolbar" }, []);

  if (caps.updateModelContext) {
    actionRow.appendChild(
      el(
        "button",
        {
          type: "button",
          className: "btn",
          onClick: async () => {
            const summaryText = `Inventa Component Dossier: ${comp.mpn} (${comp.manufacturer}, ${comp.package}, LCSC: ${comp.lcsc_id || "n/a"}) — ${(comp.specs || []).length} specs, ${(comp.pins || []).length} pins.`;
            await app.updateModelContext({
              content: [
                {
                  type: "text",
                  text: summaryText,
                  _meta: {
                    "com.google.antigravity/ui": {
                      label: `Inventa: ${comp.mpn}`,
                      description: comp.summary || summaryText,
                    },
                  },
                },
              ],
            });
          },
        },
        ["Pin to Chat Context"]
      )
    );
  }

  if (caps.message) {
    actionRow.appendChild(
      el(
        "button",
        {
          type: "button",
          className: "btn",
          onClick: async () => {
            await app.sendMessage({
              role: "user",
              content: [
                {
                  type: "text",
                  text: `Review component ${comp.mpn} in Inventa and compile a schematic & layout checklist.`,
                },
              ],
            });
          },
        },
        ["Request Checklist in Chat"]
      )
    );
  }

  const tabs = [
    { id: "specs", label: `Specs (${(comp.specs || []).length})` },
    { id: "pins", label: `Pins (${(comp.pins || []).length})` },
    { id: "notes", label: `Rules (${(comp.design_notes || []).length})` },
    { id: "pdf", label: `Datasheet (${(comp.documents || []).length})` },
  ];

  const tabBar = el(
    "div",
    { className: "tabbar" },
    tabs.map((t) =>
      el(
        "button",
        {
          type: "button",
          className: activeTab === t.id ? "tab active" : "tab",
          onClick: () => {
            activeTab = t.id;
            renderView(currentPayload);
          },
        },
        [t.label]
      )
    )
  );

  let bodyNode = null;
  if (activeTab === "specs") {
    const rows = (comp.specs || []).map((s) =>
      el("tr", {}, [
        el("td", { text: s.display_name }),
        el("td", {
          className: "mono",
          text: [
            s.min_val !== null ? `min ${s.min_val}` : null,
            s.typ_val !== null ? `typ ${s.typ_val}` : s.text_val || null,
            s.max_val !== null ? `max ${s.max_val}` : null,
          ]
            .filter(Boolean)
            .join(" / ") + (s.unit ? ` ${s.unit}` : ""),
        }),
        el("td", { className: "muted", text: s.source_page ? `p.${s.source_page}` : "—" }),
      ])
    );
    bodyNode =
      rows.length > 0
        ? el("div", { className: "table-scroll" }, [
            el("table", {}, [
              el("thead", {}, [
                el("tr", {}, [
                  el("th", { text: "Parameter" }),
                  el("th", { text: "Value" }),
                  el("th", { text: "Page" }),
                ]),
              ]),
              el("tbody", {}, rows),
            ]),
          ])
        : el("p", { className: "muted", text: "No structured specifications." });
  } else if (activeTab === "pins") {
    const rows = (comp.pins || []).map((p) =>
      el("tr", {}, [
        el("td", { className: "mono", text: p.pin_number }),
        el("td", { className: "mono", text: p.pin_name }),
        el("td", { text: p.electrical_type }),
        el("td", { text: p.required_external || p.description || "—" }),
      ])
    );
    bodyNode =
      rows.length > 0
        ? el("div", { className: "table-scroll" }, [
            el("table", {}, [
              el("thead", {}, [
                el("tr", {}, [
                  el("th", { text: "#" }),
                  el("th", { text: "Pin" }),
                  el("th", { text: "Type" }),
                  el("th", { text: "Function / External Circuit" }),
                ]),
              ]),
              el("tbody", {}, rows),
            ]),
          ])
        : el("p", { className: "muted", text: "No pinout data recorded." });
  } else if (activeTab === "notes") {
    const items = (comp.design_notes || []).map((n) =>
      el("div", { className: "note" }, [
        el("strong", { text: `[${n.severity.toUpperCase()}] ${n.title}` }),
        el("div", { className: "muted", text: n.content }),
      ])
    );
    bodyNode =
      items.length > 0
        ? el("div", { className: "stack" }, items)
        : el("p", { className: "muted", text: "No design notes recorded." });
  } else {
    const doc = (comp.documents || [])[0];
    if (!doc) {
      bodyNode = el("p", { className: "muted", text: "No PDF attached." });
    } else {
      let pg = 1;
      const statusNode = el("span", { className: "muted mono", text: `Page 1 / ${doc.page_count}` });
      const imgNode = el("img", { className: "preview-img", alt: "Datasheet page", hidden: true });
      const nav = el("div", { className: "toolbar" }, [
        el(
          "button",
          {
            type: "button",
            className: "btn",
            onClick: () => {
              if (pg > 1) {
                pg -= 1;
                loadPagePreview(doc.id, pg, imgNode, statusNode);
              }
            },
          },
          ["← Prev"]
        ),
        statusNode,
        el(
          "button",
          {
            type: "button",
            className: "btn",
            onClick: () => {
              if (pg < doc.page_count) {
                pg += 1;
                loadPagePreview(doc.id, pg, imgNode, statusNode);
              }
            },
          },
          ["Next →"]
        ),
      ]);
      bodyNode = el("div", { className: "stack" }, [nav, imgNode]);
      if (doc.mime_type === "application/pdf") {
        loadPagePreview(doc.id, 1, imgNode, statusNode);
      }
    }
  }

  return el("div", { className: "card stack" }, [
    el("div", { className: "header-row" }, [
      el("div", {}, [
        el("h2", { className: "title mono", text: comp.mpn }),
        el("div", {
          className: "muted",
          text: `${comp.manufacturer || "—"} · ${comp.category} · ${comp.package || "—"}${comp.lcsc_id ? " · " + comp.lcsc_id : ""}`,
        }),
      ]),
    ]),
    comp.summary ? el("div", { className: "summary", text: comp.summary }) : null,
    actionRow.childNodes.length > 0 ? actionRow : null,
    tabBar,
    bodyNode,
  ]);
}

function renderView(data) {
  if (!data) {
    renderLoading();
    return;
  }
  if (data.view === "compare") {
    renderComparison(data);
    return;
  }

  const wrapper = el("div", { className: "shell" }, []);

  if (data.catalog && Array.isArray(data.catalog.items)) {
    const searchInput = el("input", {
      type: "search",
      className: "input",
      placeholder: "Search Inventa (MPN, pin, full text)…",
      value: (data.active_filters && data.active_filters.query) || "",
    });
    const searchForm = el(
      "form",
      {
        className: "toolbar",
        onSubmit: (e) => {
          e.preventDefault();
          fetchExplorerState(searchInput.value.trim(), "");
        },
      },
      [searchInput, el("button", { type: "submit", className: "btn", text: "Search" })]
    );

    const pills = data.catalog.items.slice(0, 20).map((it) =>
      el(
        "button",
        {
          type: "button",
          className:
            data.selected_component && data.selected_component.id === it.id
              ? "pill active mono"
              : "pill mono",
          onClick: () => fetchExplorerState(searchInput.value.trim(), it.mpn),
        },
        [it.mpn]
      )
    );

    wrapper.appendChild(
      el("div", { className: "card stack" }, [
        searchForm,
        pills.length > 0
          ? el("div", { className: "pill-row" }, pills)
          : el("div", { className: "muted", text: "No components in Inventa yet." }),
      ])
    );
  }

  if (data.selected_component) {
    wrapper.appendChild(renderDossierBlock(data.selected_component));
  }

  root().replaceChildren(wrapper);
}

// Register handlers BEFORE connect() per MCP App spec
app.ontoolinput = () => renderLoading();
app.ontoolresult = (result) => {
  if (result && result.structuredContent) {
    currentPayload = result.structuredContent;
    renderView(currentPayload);
  } else {
    fetchExplorerState("", "");
  }
};
app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles && ctx.styles.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function start() {
  renderLoading();
  await app.connect();
  const ctx = app.getHostContext();
  if (ctx && ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx && ctx.styles && ctx.styles.variables) applyHostStyleVariables(ctx.styles.variables);
}

start();
