/* Inventa Web Studio Frontend — Zero-XSS pure DOM client */
(() => {
  "use strict";

  const state = {
    status: null,
    components: [],
    activeCategory: "",
    selectedComponent: null,
    activeDocId: null,
    activePage: 1,
    activeTotalPages: 1,
    highlightTerm: "",
    compareSet: new Set(),
    projects: [],
    themeMode: "system",
  };

  function byId(id) {
    return document.getElementById(id);
  }

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "className") {
        node.className = String(v);
      } else if (k === "text") {
        node.textContent = String(v);
      } else if (k.startsWith("on") && typeof v === "function") {
        node.addEventListener(k.slice(2).toLowerCase(), v);
      } else if (v === true) {
        node.setAttribute(k, "");
      } else {
        node.setAttribute(k, String(v));
      }
    }
    for (const child of children) {
      if (child === null || child === undefined) continue;
      if (typeof child === "string" || typeof child === "number") {
        node.appendChild(document.createTextNode(String(child)));
      } else {
        node.appendChild(child);
      }
    }
    return node;
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, options);
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const errJson = await resp.json();
        if (errJson && errJson.detail) detail = String(errJson.detail);
      } catch {
        // ignore parse failure
      }
      throw new Error(detail);
    }
    const ct = resp.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      return resp.json();
    }
    return resp.text();
  }

  /* Dialog Light-Dismiss Fallback (modern-web-guidance) */
  function initDialogs() {
    const dialogs = document.querySelectorAll("dialog");
    const hasNativeClosedBy = "closedBy" in HTMLDialogElement.prototype;

    for (const dlg of dialogs) {
      if (!hasNativeClosedBy) {
        dlg.addEventListener("click", (event) => {
          if (event.target !== dlg) return;
          const rect = dlg.getBoundingClientRect();
          const inside =
            rect.top <= event.clientY &&
            event.clientY <= rect.top + rect.height &&
            rect.left <= event.clientX &&
            event.clientX <= rect.left + rect.width;
          if (!inside) dlg.close();
        });
      }
    }

    for (const closeBtn of document.querySelectorAll("[data-close-dialog]")) {
      closeBtn.addEventListener("click", () => {
        const target = byId(closeBtn.getAttribute("data-close-dialog"));
        if (target) target.close();
      });
    }
  }

  /* Accessible Single-Row Tabs (modern-web-guidance) */
  function selectTab(tabId) {
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    for (const tab of tabs) {
      const isSelected = tab.id === tabId;
      tab.setAttribute("aria-selected", isSelected ? "true" : "false");
      tab.setAttribute("tabindex", isSelected ? "0" : "-1");
      const panel = byId(tab.getAttribute("data-panel"));
      if (panel) {
        if (isSelected) {
          panel.removeAttribute("hidden");
          panel.setAttribute("tabindex", "0");
          tab.scrollIntoView({ block: "nearest", inline: "nearest" });
        } else {
          panel.setAttribute("hidden", "until-found");
          panel.removeAttribute("tabindex");
        }
      }
    }
  }

  function initTabs() {
    const tablist = document.querySelector('[role="tablist"]');
    if (!tablist) return;
    const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));

    for (const tab of tabs) {
      tab.addEventListener("click", () => selectTab(tab.id));
      const panel = byId(tab.getAttribute("data-panel"));
      if (panel) {
        panel.addEventListener("beforematch", () => selectTab(tab.id));
      }
    }

    tablist.addEventListener("keydown", (e) => {
      const idx = tabs.indexOf(document.activeElement);
      if (idx < 0) return;
      let nextIdx = -1;
      if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
      if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
      if (e.key === "Home") nextIdx = 0;
      if (e.key === "End") nextIdx = tabs.length - 1;
      if (nextIdx >= 0) {
        e.preventDefault();
        tabs[nextIdx].focus();
        selectTab(tabs[nextIdx].id);
      }
    });
  }

  /* Theme Toggle */
  function initTheme() {
    const btn = byId("btnThemeToggle");
    const label = byId("themeIconLabel");
    const modes = ["system", "dark", "light"];
    const labels = { system: "System", dark: "Dark", light: "Light" };

    btn.addEventListener("click", () => {
      const next = modes[(modes.indexOf(state.themeMode) + 1) % modes.length];
      state.themeMode = next;
      if (next === "system") {
        document.documentElement.removeAttribute("data-theme");
      } else {
        document.documentElement.setAttribute("data-theme", next);
      }
      label.textContent = labels[next];
    });
  }

  /* Status & Metrics */
  async function refreshStatus() {
    const st = await apiFetch("/api/v1/status");
    state.status = st;
    const c = st.counts;
    byId("statComponents").textContent = String(c.components);
    byId("statDocuments").textContent = String(c.documents);
    byId("statPages").textContent = String(c.indexed_pages);
    byId("statSpecs").textContent = String(c.specs);
    byId("statPinsNotes").textContent = `${c.pins} / ${c.design_notes}`;

    const dot = byId("statHealthDot");
    const txt = byId("statHealthText");
    if (st.healthy) {
      dot.style.background = "#10b981";
      txt.textContent = "CAS & FTS5 synced";
    } else {
      dot.style.background = "#f59e0b";
      txt.textContent = "Vault check required";
    }

    renderCategoryChips(st.categories || []);
  }

  function renderCategoryChips(categories) {
    const container = byId("categoryChips");
    const chips = [
      el(
        "button",
        {
          type: "button",
          className: "chip",
          "aria-pressed": state.activeCategory === "" ? "true" : "false",
          onClick: () => {
            state.activeCategory = "";
            loadCatalog();
            renderCategoryChips(categories);
          },
        },
        ["All"]
      ),
    ];

    for (const cat of categories) {
      chips.push(
        el(
          "button",
          {
            type: "button",
            className: "chip tabular-nums",
            "aria-pressed": state.activeCategory === cat.category ? "true" : "false",
            onClick: () => {
              state.activeCategory = cat.category;
              loadCatalog();
              renderCategoryChips(categories);
            },
          },
          [`${cat.category} (${cat.count})`]
        )
      );
    }
    container.replaceChildren(...chips);
  }

  async function loadCatalog() {
    byId("searchHitsBanner").hidden = true;
    const params = new URLSearchParams();
    if (state.activeCategory) params.set("category", state.activeCategory);
    const data = await apiFetch(`/api/v1/components?${params.toString()}`);
    state.components = data.items || [];
    renderComponentList(state.components);

    if (!state.selectedComponent && state.components.length > 0) {
      await selectComponent(state.components[0].slug);
    } else if (state.components.length === 0) {
      byId("emptyDossierState").hidden = false;
      byId("activeDossierContent").hidden = true;
    }
  }

  function renderComponentList(items) {
    const list = byId("componentList");
    if (!items || items.length === 0) {
      list.replaceChildren(
        el("div", { className: "empty-state" }, [
          el("p", { className: "empty-desc", text: "No components match the current filter." }),
        ])
      );
      return;
    }

    const cards = items.map((comp) => {
      const isCurrent =
        state.selectedComponent && state.selectedComponent.id === comp.id;
      const counts = comp.counts || {};
      return el(
        "button",
        {
          type: "button",
          className: "comp-card",
          role: "listitem",
          "aria-current": isCurrent ? "true" : "false",
          onClick: () => selectComponent(comp.slug || comp.mpn),
        },
        [
          el("div", { className: "comp-card-top" }, [
            el("span", { className: "comp-mpn", text: comp.mpn }),
            comp.lcsc_id
              ? el("span", { className: "badge badge-info", text: comp.lcsc_id })
              : null,
          ]),
          el("div", {
            className: "comp-mfg",
            text: `${comp.manufacturer || "Unknown manufacturer"} · ${comp.category}`,
          }),
          el("div", { className: "comp-meta-row tabular-nums" }, [
            comp.package ? el("span", { className: "badge", text: comp.package }) : null,
            counts.documents !== undefined
              ? el("span", { text: `${counts.documents} PDF · ${counts.specs || 0} specs · ${counts.pins || 0} pins` })
              : null,
          ]),
        ]
      );
    });
    list.replaceChildren(...cards);
  }

  async function selectComponent(identifier, jumpTarget = null) {
    const dos = await apiFetch(`/api/v1/components/${encodeURIComponent(identifier)}`);
    state.selectedComponent = dos;
    byId("emptyDossierState").hidden = true;
    byId("activeDossierContent").hidden = false;

    renderComponentList(state.components);
    renderDossierHeader(dos);
    renderSpecsTab(dos);
    renderPinsTab(dos);
    renderNotesTab(dos);
    await renderDatasheetTab(dos, jumpTarget);
    await renderProjectsTab(dos);
  }

  function renderDossierHeader(dos) {
    byId("dossierMpn").textContent = dos.mpn;
    byId("dossierSummary").textContent =
      dos.summary || "No summary recorded yet.";

    const badges = [
      el("span", { className: "badge badge-info", text: dos.category }),
      dos.package ? el("span", { className: "badge", text: dos.package }) : null,
      dos.lcsc_id
        ? el("span", { className: "badge badge-success", text: `LCSC ${dos.lcsc_id}` })
        : null,
      el("span", {
        className: dos.rohs_compliant ? "badge badge-success" : "badge badge-warning",
        text: dos.rohs_compliant ? "RoHS" : "Non-RoHS",
      }),
    ];
    for (const tag of (dos.tags || []).slice(0, 6)) {
      badges.push(el("span", { className: "badge", text: `#${tag}` }));
    }
    byId("dossierBadges").replaceChildren(...badges.filter(Boolean));

    const metaItems = [
      el("span", { text: `Manufacturer: ${dos.manufacturer || "—"}` }),
      el("span", { text: `Status: ${dos.lifecycle_status}` }),
      dos.kicad_footprint
        ? el("span", { text: `KiCad Footprint: ${dos.kicad_footprint}` })
        : null,
      dos.aliases && dos.aliases.length > 0
        ? el("span", { text: `Aliases: ${dos.aliases.join(", ")}` })
        : null,
    ];
    byId("dossierMetaGrid").replaceChildren(...metaItems.filter(Boolean));

    byId("countSpecs").textContent = String((dos.specs || []).length);
    byId("countPins").textContent = String((dos.pins || []).length);
    byId("countNotes").textContent = String((dos.design_notes || []).length);
    byId("countDocs").textContent = String((dos.documents || []).length);

    const chk = byId("chkCompareCurrent");
    chk.checked = state.compareSet.has(dos.mpn);
    chk.onchange = () => {
      if (chk.checked) {
        state.compareSet.add(dos.mpn);
      } else {
        state.compareSet.delete(dos.mpn);
      }
      updateCompareButton();
    };
  }

  function jumpToDatasheetPage(docId, pageNum, term = "") {
    if (!state.selectedComponent) return;
    const docs = state.selectedComponent.documents || [];
    if (docs.length === 0) return;
    const targetDocId = docId || docs[0].id;
    state.activeDocId = targetDocId;
    state.activePage = pageNum || 1;
    state.highlightTerm = term || "";
    byId("highlightTermsInput").value = state.highlightTerm;
    byId("docSelect").value = String(targetDocId);
    selectTab("tab-datasheet");
    updateDatasheetPageView();
  }

  function makeCitationBtn(docId, pageNum, term = "") {
    if (!pageNum) return el("span", { text: "—" });
    return el(
      "button",
      {
        type: "button",
        className: "cite-btn tabular-nums",
        title: "Jump to datasheet page",
        onClick: () => jumpToDatasheetPage(docId, pageNum, term),
      },
      [`p. ${pageNum}`]
    );
  }

  function renderSpecsTab(dos) {
    const container = byId("specsContainer");
    const specs = dos.specs || [];
    if (specs.length === 0) {
      container.replaceChildren(
        el("div", { className: "empty-state" }, [
          el("p", {
            className: "empty-desc",
            text: "No structured specifications recorded yet. MCP agents can extract and persist them directly from the datasheet via upsert_component_specs.",
          }),
        ])
      );
      return;
    }

    const rows = specs.map((s) => {
      const fmtVal = (v) => (v === null || v === undefined ? "—" : String(v));
      const typDisplay =
        s.typ_val !== null && s.typ_val !== undefined
          ? String(s.typ_val)
          : s.text_val || "—";
      return el("tr", {}, [
        el("td", { "data-label": "Group", text: s.group_name }),
        el("td", { "data-label": "Parameter" }, [
          el("strong", { text: s.display_name }),
          el("div", {
            style: "font-family: var(--font-mono); font-size: 0.74rem; color: var(--text-muted);",
            text: s.spec_key,
          }),
        ]),
        el("td", { className: "tabular-nums", "data-label": "Min", text: fmtVal(s.min_val) }),
        el("td", { className: "tabular-nums", "data-label": "Typ", text: typDisplay }),
        el("td", { className: "tabular-nums", "data-label": "Max", text: fmtVal(s.max_val) }),
        el("td", { "data-label": "Unit", text: s.unit || "—" }),
        el("td", { "data-label": "Conditions", text: s.conditions || "—" }),
        el("td", { "data-label": "Source" }, [
          makeCitationBtn(s.source_document_id, s.source_page, s.display_name),
        ]),
      ]);
    });

    const table = el(
      "div",
      { className: "table-wrapper", tabindex: "0", role: "region", "aria-label": "Parametric specifications" },
      [
        el("table", { className: "data-table" }, [
          el("thead", {}, [
            el("tr", {}, [
              el("th", { text: "Group" }),
              el("th", { text: "Parameter" }),
              el("th", { text: "Min" }),
              el("th", { text: "Typ" }),
              el("th", { text: "Max" }),
              el("th", { text: "Unit" }),
              el("th", { text: "Conditions" }),
              el("th", { text: "Source" }),
            ]),
          ]),
          el("tbody", {}, rows),
        ]),
      ]
    );
    container.replaceChildren(table);
  }

  function renderPinsTab(dos) {
    const container = byId("pinsContainer");
    const pins = dos.pins || [];
    if (pins.length === 0) {
      container.replaceChildren(
        el("div", { className: "empty-state" }, [
          el("p", {
            className: "empty-desc",
            text: "No pinout recorded yet.",
          }),
        ])
      );
      return;
    }

    const typeBadgeClass = (t) => {
      if (t === "power_in" || t === "power_out") return "badge badge-danger";
      if (t === "boot_strap") return "badge badge-warning";
      if (t === "gnd") return "badge";
      return "badge badge-info";
    };

    const rows = pins.map((p) =>
      el("tr", {}, [
        el("td", {
          className: "tabular-nums",
          "data-label": "Pin #",
          style: "font-family: var(--font-mono); font-weight: 700;",
          text: p.pin_number,
        }),
        el("td", {
          "data-label": "Name",
          style: "font-family: var(--font-mono); font-weight: 600;",
          text: p.pin_name,
        }),
        el("td", { "data-label": "Type" }, [
          el("span", { className: typeBadgeClass(p.electrical_type), text: p.electrical_type }),
        ]),
        el("td", {
          "data-label": "Alternate Functions",
          text: (p.alternate_functions || []).join(", ") || "—",
        }),
        el("td", {
          "data-label": "Required External",
          text: p.required_external || "—",
        }),
        el("td", { "data-label": "Description", text: p.description || "—" }),
        el("td", { "data-label": "Source" }, [
          makeCitationBtn(p.source_document_id, p.source_page, p.pin_name),
        ]),
      ])
    );

    container.replaceChildren(
      el(
        "div",
        { className: "table-wrapper", tabindex: "0", role: "region", "aria-label": "Component pinout" },
        [
          el("table", { className: "data-table" }, [
            el("thead", {}, [
              el("tr", {}, [
                el("th", { text: "Pin #" }),
                el("th", { text: "Name" }),
                el("th", { text: "Type" }),
                el("th", { text: "Alternate Functions" }),
                el("th", { text: "Required External" }),
                el("th", { text: "Description" }),
                el("th", { text: "Source" }),
              ]),
            ]),
            el("tbody", {}, rows),
          ]),
        ]
      )
    );
  }

  function renderNotesTab(dos) {
    const container = byId("notesContainer");
    const notes = dos.design_notes || [];
    if (notes.length === 0) {
      container.replaceChildren(
        el("div", { className: "empty-state" }, [
          el("p", {
            className: "empty-desc",
            text: "No design rules or errata recorded for this component yet.",
          }),
        ])
      );
      return;
    }

    const sevBadge = (s) => {
      if (s === "critical") return "badge badge-danger";
      if (s === "important") return "badge badge-warning";
      return "badge badge-success";
    };

    const cards = notes.map((n) =>
      el("article", { className: `note-card note-card-${n.severity}` }, [
        el("div", { style: "display:flex; justify-content:space-between; gap:8px; align-items:center;" }, [
          el("div", { style: "display:flex; gap:6px;" }, [
            el("span", { className: sevBadge(n.severity), text: n.severity.toUpperCase() }),
            el("span", { className: "badge", text: n.note_type }),
          ]),
          n.source_page ? makeCitationBtn(n.source_document_id, n.source_page) : null,
        ]),
        el("h3", { className: "note-title", text: n.title }),
        el("p", { className: "note-body", text: n.content }),
      ])
    );
    container.replaceChildren(el("div", { className: "notes-grid" }, cards));
  }

  async function renderDatasheetTab(dos, jumpTarget = null) {
    const docs = dos.documents || [];
    const select = byId("docSelect");
    select.replaceChildren();

    if (docs.length === 0) {
      select.appendChild(el("option", { value: "", text: "No document attached" }));
      byId("tocList").replaceChildren(
        el("p", { className: "empty-desc", text: "No datasheet attached." })
      );
      byId("pageRenderImg").removeAttribute("src");
      byId("extractedPageText").textContent = "";
      return;
    }

    for (const d of docs) {
      select.appendChild(
        el("option", {
          value: String(d.id),
          text: `[${d.doc_type}] ${d.title} (${d.page_count} p.)`,
        })
      );
    }

    state.activeDocId = jumpTarget ? jumpTarget.docId : docs[0].id;
    state.activePage = jumpTarget ? jumpTarget.page : 1;
    state.highlightTerm = jumpTarget ? jumpTarget.term || "" : "";
    byId("highlightTermsInput").value = state.highlightTerm;
    select.value = String(state.activeDocId);

    select.onchange = () => {
      state.activeDocId = Number(select.value);
      state.activePage = 1;
      populateTocForActiveDoc();
      updateDatasheetPageView();
    };

    populateTocForActiveDoc();
    if (jumpTarget) {
      selectTab("tab-datasheet");
    }
    await updateDatasheetPageView();
  }

  function populateTocForActiveDoc() {
    const docs = (state.selectedComponent && state.selectedComponent.documents) || [];
    const doc = docs.find((d) => d.id === Number(state.activeDocId)) || docs[0];
    if (!doc) return;
    state.activeTotalPages = Math.max(1, doc.page_count || 1);
    byId("pageTotalLabel").textContent = String(state.activeTotalPages);
    byId("pageNumberInput").max = String(state.activeTotalPages);
    byId("rawPdfLink").href = `/api/v1/documents/${doc.id}/raw`;

    const toc = doc.toc || [];
    const tocList = byId("tocList");
    if (toc.length === 0) {
      tocList.replaceChildren(
        el("p", { className: "empty-desc", text: "No outline entries detected." })
      );
      return;
    }

    const items = toc.map((entry) =>
      el(
        "button",
        {
          type: "button",
          className: "toc-btn",
          style: `padding-left: ${Math.min(28, 8 + ((entry.level || 1) - 1) * 10)}px`,
          onClick: () => {
            state.activePage = Number(entry.page || 1);
            updateDatasheetPageView();
          },
        },
        [
          el("span", { text: entry.title }),
          el("span", {
            className: "tabular-nums",
            style: "color: var(--text-muted); font-family: var(--font-mono);",
            text: String(entry.page),
          }),
        ]
      )
    );
    tocList.replaceChildren(...items);
  }

  async function updateDatasheetPageView() {
    if (!state.activeDocId) return;
    const docs = (state.selectedComponent && state.selectedComponent.documents) || [];
    const doc = docs.find((d) => d.id === Number(state.activeDocId));
    const pageNum = Math.max(1, Math.min(state.activePage, state.activeTotalPages));
    state.activePage = pageNum;
    byId("pageNumberInput").value = String(pageNum);

    const img = byId("pageRenderImg");
    if (doc && doc.mime_type === "application/pdf") {
      const q = new URLSearchParams({ dpi: "150" });
      if (state.highlightTerm.trim()) q.set("highlight", state.highlightTerm.trim());
      img.hidden = false;
      img.src = `/api/v1/documents/${state.activeDocId}/render/${pageNum}.png?${q.toString()}`;
    } else {
      img.hidden = true;
    }

    try {
      const pgRes = await apiFetch(
        `/api/v1/documents/${state.activeDocId}/pages?start_page=${pageNum}&end_page=${pageNum}`
      );
      const pg = (pgRes.pages || [])[0];
      if (pg) {
        let content = pg.text_content || "(No extractable text on this page)";
        if (pg.tables_markdown) {
          content += "\n\n--- Extracted Tables ---\n" + pg.tables_markdown;
        }
        byId("extractedPageText").textContent = content;
      }
    } catch (err) {
      byId("extractedPageText").textContent = `Error loading page ${pageNum}: ${err.message}`;
    }
  }

  /* Projects & BOM Tab */
  async function renderProjectsTab(dos) {
    const container = byId("projectsContainer");
    const res = await apiFetch("/api/v1/projects");
    state.projects = res.projects || [];

    const createForm = el(
      "form",
      {
        className: "datasheet-toolbar",
        onSubmit: async (e) => {
          e.preventDefault();
          const nameInp = byId("newProjectNameInp");
          if (!nameInp.value.trim()) return;
          await apiFetch("/api/v1/projects", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: nameInp.value.trim() }),
          });
          nameInp.value = "";
          await renderProjectsTab(dos);
        },
      },
      [
        el("input", {
          type: "text",
          id: "newProjectNameInp",
          placeholder: "Create new hardware project (e.g. ESP32 Sensor Node)…",
          style: "flex: 1; min-width: 220px;",
        }),
        el("button", { type: "submit", className: "btn btn-secondary btn-sm", text: "+ Create Project" }),
      ]
    );

    const projBlocks = [];
    for (const p of state.projects) {
      const fullProj = await apiFetch(`/api/v1/projects/${encodeURIComponent(p.slug)}`);
      projBlocks.push(
        el("div", { className: "note-card", style: "margin-bottom: 12px;" }, [
          el("div", { style: "display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px; align-items:center;" }, [
            el("div", {}, [
              el("strong", { text: fullProj.name }),
              el("span", {
                className: "badge tabular-nums",
                style: "margin-left: 8px;",
                text: `${(fullProj.items || []).length} BOM items`,
              }),
            ]),
            el("div", { style: "display:flex; gap:6px; flex-wrap:wrap;" }, [
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: async () => {
                    const refdes = window.prompt(`RefDes for ${dos.mpn} in ${fullProj.name}:`, "U1");
                    if (!refdes) return;
                    await apiFetch(`/api/v1/projects/${encodeURIComponent(p.slug)}/items`, {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({
                        component_identifier: dos.mpn,
                        refdes: refdes.trim(),
                        quantity: 1,
                      }),
                    });
                    await renderProjectsTab(dos);
                  },
                },
                [`+ Add ${dos.mpn} to BOM`]
              ),
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-secondary btn-sm",
                  onClick: () => openChecklistOverlay({ project_slug: p.slug }),
                },
                ["Run Project Checklist"]
              ),
              el(
                "a",
                {
                  className: "btn btn-ghost btn-sm",
                  href: `/api/v1/projects/${encodeURIComponent(p.slug)}/export?fmt=jlcpcb_csv`,
                  target: "_blank",
                },
                ["JLCPCB CSV"]
              ),
            ]),
          ]),
        ])
      );
    }

    container.replaceChildren(
      createForm,
      projBlocks.length > 0
        ? el("div", {}, projBlocks)
        : el("p", { className: "empty-desc", text: "No hardware projects created yet." })
    );
  }

  /* Global Hybrid Search */
  function initSearch() {
    const inp = byId("globalSearchInput");
    let timer = null;

    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        inp.focus();
        inp.select();
      }
    });

    inp.addEventListener("input", () => {
      window.clearTimeout(timer);
      const q = inp.value.trim();
      if (!q) {
        loadCatalog();
        return;
      }
      timer = window.setTimeout(() => executeSearch(q), 220);
    });
  }

  async function executeSearch(query) {
    const params = new URLSearchParams({ q: query, limit: "25" });
    if (state.activeCategory) params.set("category", state.activeCategory);
    const res = await apiFetch(`/api/v1/search?${params.toString()}`);

    if (res.components && res.components.length > 0) {
      renderComponentList(res.components);
    }

    const banner = byId("searchHitsBanner");
    const pageHits = res.datasheet_pages || [];
    if (pageHits.length === 0) {
      banner.hidden = true;
      return;
    }

    banner.hidden = false;
    const hitNodes = [
      el("strong", { text: `${pageHits.length} matches inside datasheet pages:` }),
    ];
    for (const hit of pageHits.slice(0, 6)) {
      const cleanSnippet = String(hit.text_snippet || hit.table_snippet || "").slice(0, 130);
      hitNodes.push(
        el(
          "button",
          {
            type: "button",
            className: "page-hit-btn",
            onClick: () => {
              if (hit.component_slug || hit.component_mpn) {
                selectComponent(hit.component_slug || hit.component_mpn, {
                  docId: hit.document_id,
                  page: hit.page_number,
                  term: query.split(/\s+/)[0],
                });
              }
            },
          },
          [
            el("strong", {
              text: `${hit.component_mpn || hit.document_title} · p. ${hit.page_number}`,
            }),
            el("div", { style: "color: var(--text-secondary);", text: cleanSnippet }),
          ]
        )
      );
    }
    banner.replaceChildren(...hitNodes);
  }

  /* Parametric SI Filter */
  function initParametricFilter() {
    byId("parametricFilterForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const key = byId("filterSpecKey").value.trim();
      const op = byId("filterOp").value;
      const val = byId("filterVal").value.trim();
      if (!key || !val) return;
      try {
        const res = await apiFetch("/api/v1/filter", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            category: state.activeCategory,
            constraints: [{ spec_key: key, op, value: val }],
          }),
        });
        renderComponentList(res.components || []);
      } catch (err) {
        window.alert(`Filter error: ${err.message}`);
      }
    });

    byId("btnResetFilters").addEventListener("click", () => {
      byId("filterSpecKey").value = "";
      byId("filterVal").value = "";
      state.activeCategory = "";
      loadCatalog();
    });
  }

  /* Comparison & Design Checklist Overlays */
  function updateCompareButton() {
    const count = state.compareSet.size;
    byId("compareCount").textContent = String(count);
    byId("btnOpenCompare").disabled = count < 2;
  }

  async function openCompareOverlay() {
    const identifiers = Array.from(state.compareSet);
    if (identifiers.length < 2) return;
    const res = await apiFetch("/api/v1/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ identifiers }),
    });
    const mpns = (res.components || []).map((c) => c.mpn);
    byId("overlayDialogTitle").textContent = `Component Comparison (${mpns.join(" vs. ")})`;

    const headCells = [el("th", { text: "Parameter" })].concat(
      mpns.map((m) => el("th", { text: m }))
    );
    const bodyRows = [
      el(
        "tr",
        {},
        [el("td", {}, [el("strong", { text: "Package" })])].concat(
          (res.components || []).map((c) => el("td", { text: c.package || "—" }))
        )
      ),
      el(
        "tr",
        {},
        [el("td", {}, [el("strong", { text: "LCSC ID" })])].concat(
          (res.components || []).map((c) => el("td", { text: c.lcsc_id || "—" }))
        )
      ),
    ];

    for (const row of res.spec_matrix || []) {
      bodyRows.push(
        el(
          "tr",
          {},
          [el("td", {}, [el("strong", { text: row.display_name })])].concat(
            mpns.map((m) =>
              el("td", { className: "tabular-nums", text: row.values[m] || "—" })
            )
          )
        )
      );
    }

    byId("overlayDialogBody").replaceChildren(
      el("div", { className: "table-wrapper", tabindex: "0" }, [
        el("table", { className: "data-table" }, [
          el("thead", {}, [el("tr", {}, headCells)]),
          el("tbody", {}, bodyRows),
        ]),
      ])
    );
    byId("overlayDialog").showModal();
  }

  async function openChecklistOverlay(payload) {
    const res = await apiFetch("/api/v1/checklist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    byId("overlayDialogTitle").textContent = "Hardware Design & ERC/DRC Checklist";

    const items = [];
    for (const gap of res.coverage_gaps || []) {
      items.push(el("div", { className: "alert alert-danger", text: gap }));
    }
    for (const r of res.design_rules || []) {
      items.push(
        el("div", { className: `note-card note-card-${r.severity}` }, [
          el("strong", { text: `[${r.severity.toUpperCase()}] ${r.mpn} — ${r.title}` }),
          el("p", { className: "note-body", text: r.content }),
        ])
      );
    }
    for (const p of res.pin_external_requirements || []) {
      items.push(
        el("div", { className: "note-card note-card-important" }, [
          el("strong", { text: `${p.mpn} Pin ${p.pin_number} (${p.pin_name})` }),
          el("p", { className: "note-body", text: p.required_external }),
        ])
      );
    }

    byId("overlayDialogBody").replaceChildren(
      ...(items.length > 0
        ? items
        : [el("p", { className: "empty-desc", text: "No open design rules or warnings." })])
    );
    byId("overlayDialog").showModal();
  }

  /* Datasheet Ingestion Modal */
  function initIngestModal() {
    const dlg = byId("ingestDialog");
    const openFn = () => {
      byId("ingestErrorMsg").hidden = true;
      dlg.showModal();
    };
    byId("btnOpenIngest").addEventListener("click", openFn);
    byId("btnEmptyIngest").addEventListener("click", openFn);

    byId("ingestForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = byId("btnSubmitIngest");
      const errBox = byId("ingestErrorMsg");
      errBox.hidden = true;
      btn.disabled = true;
      const origText = btn.textContent;
      btn.textContent = "Indexing PDF & tables…";

      try {
        const fileInp = byId("ingestFile");
        const urlVal = byId("ingestUrl").value.trim();
        let res = null;

        if (fileInp.files && fileInp.files.length > 0) {
          const fd = new FormData();
          fd.append("file", fileInp.files[0]);
          fd.append("mpn", byId("ingestMpn").value.trim());
          fd.append("manufacturer", byId("ingestManufacturer").value.trim());
          fd.append("lcsc_id", byId("ingestLcsc").value.trim());
          fd.append("category", byId("ingestCategory").value.trim());
          fd.append("package", byId("ingestPackage").value.trim());
          fd.append("doc_type", byId("ingestDocType").value);
          res = await apiFetch("/api/v1/ingest/upload", { method: "POST", body: fd });
        } else if (urlVal) {
          res = await apiFetch("/api/v1/ingest", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              source_url: urlVal,
              mpn: byId("ingestMpn").value.trim(),
              manufacturer: byId("ingestManufacturer").value.trim(),
              lcsc_id: byId("ingestLcsc").value.trim(),
              category: byId("ingestCategory").value.trim(),
              package: byId("ingestPackage").value.trim(),
              doc_type: byId("ingestDocType").value,
            }),
          });
        } else {
          throw new Error("Please select a local file or enter an HTTPS URL.");
        }

        dlg.close();
        byId("ingestForm").reset();
        await refreshStatus();
        await loadCatalog();
        if (res && res.component && res.component.slug) {
          await selectComponent(res.component.slug);
        }
      } catch (err) {
        errBox.textContent = err.message;
        errBox.hidden = false;
      } finally {
        btn.disabled = false;
        btn.textContent = origText;
      }
    });
  }

  /* Reader Navigation Controls */
  function initReaderControls() {
    byId("btnPrevPage").addEventListener("click", () => {
      if (state.activePage > 1) {
        state.activePage -= 1;
        updateDatasheetPageView();
      }
    });
    byId("btnNextPage").addEventListener("click", () => {
      if (state.activePage < state.activeTotalPages) {
        state.activePage += 1;
        updateDatasheetPageView();
      }
    });
    byId("pageNumberInput").addEventListener("change", (e) => {
      state.activePage = Number(e.target.value || 1);
      updateDatasheetPageView();
    });
    byId("btnApplyHighlight").addEventListener("click", () => {
      state.highlightTerm = byId("highlightTermsInput").value.trim();
      updateDatasheetPageView();
    });
    byId("btnOpenCompare").addEventListener("click", openCompareOverlay);
    byId("btnOpenBoardChecklist").addEventListener("click", () => {
      if (state.selectedComponent) {
        openChecklistOverlay({ identifiers: [state.selectedComponent.mpn] });
      }
    });
  }

  async function boot() {
    initDialogs();
    initTabs();
    initTheme();
    initSearch();
    initParametricFilter();
    initIngestModal();
    initReaderControls();
    await refreshStatus();
    await loadCatalog();
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
