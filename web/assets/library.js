(() => {
  const sections = { case: "虚构案例", prevention: "疾病预防", science: "健康科普" };
  const articles = [
    { id: "migraine", kind: "case", topic: "就医与用药", title: "反复偏头痛，怎么向医生描述？",
      summary: "把就医科室和用药问题分开问，带上发作记录。",
      paragraphs: ["虚构情景：一位曾被诊断为偏头痛的成年人，近一个月发作比以前频繁，想了解可以挂哪个科，以及常见用药类别。",
        "就诊前可记录发作日期、持续时间、伴随症状和用药情况。神经内科或头痛专病门诊可评估发作特点，并讨论急性期和预防性治疗。"],
      sources: [["北京天坛医院 · 头痛科", "https://www.bjtth.cn/Html/Departments/Main/Detail_1104.html"],
        ["NICE · 头痛诊治指南", "https://www.nice.org.uk/guidance/cg150/chapter/recommendations"]],
      question: "偏头痛挂什么科、吃什么药" },
    { id: "flu", kind: "prevention", topic: "呼吸道防护", title: "流感季，从疫苗和日常防护做起",
      summary: "接种、通风和手卫生，各自减少一种暴露风险。",
      points: ["每年按接种门诊建议评估并接种流感疫苗。",
        "室内定期开窗换气，流感流行期去人多、通风差的场所时规范佩戴口罩。",
        "咳嗽或打喷嚏时遮挡口鼻，及时洗手。"],
      sources: [["中国疾控中心 · 流感防控", "https://www.chinacdc.cn/jkyj/mygh02/ymkyfjb/lg/202606/t20260622_1837280.html"]] },
    { id: "labels", kind: "science", topic: "安全用药", title: "拿到一盒药，先核对这四项",
      summary: "通用名、剂型、规格和禁忌，比单看包装更有用。",
      paragraphs: ["询问药物作用时，提供包装上的通用名、剂型和规格。同一品牌可能有不同产品，回答的适用范围取决于具体品种。",
        "准备服用前，再看说明书的禁忌、注意事项及相互作用；不确定时带上包装和正在用的药品清单咨询药师。"],
      sources: [["吉林省药监局 · 药品说明书内容", "https://mpa.jl.gov.cn/gzfw/kpzs/ypaqzs/twzs2/202408/t20240814_8945896.html"],
        ["市场监管总局 · 药品说明书和标签管理规定", "https://www.samr.gov.cn/zw/zfxxgk/fdzdgknr/bgt/art/2023/art_b1a64fa4b9314ecabadf3c6662b70c48.html"]] },
    { id: "diarrhea", kind: "case", topic: "就医与补液", title: "急性腹泻，先搞清楚怎么分诊",
      summary: "就诊前准备好起病时间、排便次数和饮水情况。",
      paragraphs: ["虚构情景：一位成年人一天内多次腹泻，想了解该去哪个门诊，以及就诊前需要关注什么。",
        "可先咨询医院是否设有肠道门诊。向医务人员说明症状起始时间、排便次数、是否发热或便血，以及饮水和排尿情况。出现明显脱水或剧烈腹痛，应及时就医。"],
      sources: [["青岛市市立医院 · 腹泻门诊", "https://www.qingdao.gov.cn/ywdt/zwzl/ggqsydwgk/wsjk_208049/yy/qdsslyy/hjyd/gwcs/202405/t20240527_8045140.shtml"],
        ["国家疾控局 · 腹泻健康提示", "https://www.gdwc.gov.cn/zjwcwsj/gkmlpt/content/2/2025/post_2025041.html"]],
      question: "腹泻挂什么科、吃什么药" },
    { id: "blood-pressure", kind: "prevention", topic: "慢病管理", title: "预防高血压，从少盐和久坐间歇开始",
      summary: "把生活方式建议落实到买菜、做饭和日常活动。",
      points: ["做饭少放盐和咸味调料，买包装食品时比较营养标签中的钠含量。",
        "选择适合身体状况、能长期坚持的活动，例如规律步行，并减少连续久坐。",
        "定期测量血压，反复偏高时带上记录就诊。"],
      sources: [["国家卫健委 · 高血压营养和运动指导原则", "https://www.nhc.gov.cn/cms-search/downFiles/35d02ddbd7194c7dba3d2830a9c6843e.pdf"],
        ["世界卫生组织 · 高血压", "https://www.who.int/zh/news-room/fact-sheets/detail/hypertension"]] },
    { id: "norovirus", kind: "prevention", topic: "饮食卫生", title: "预防诺如病毒，从洗手和煮熟食物做起",
      summary: "饭前便后洗手，安全饮水，贝类彻底煮熟。",
      points: ["如厕后、进食前和制作食物前，用肥皂或洗手液配合流动水洗手。",
        "使用安全饮水，蔬果充分清洗，贝类食品彻底煮熟。",
        "出现呕吐或腹泻时，避免为他人准备食物。"],
      sources: [["中国疾控中心 · 诺如病毒胃肠炎健康提示", "https://www.chinacdc.cn/jkts/202604/t20260409_316196.html"],
        ["国家疾控局 · 诺如病毒防控指引", "https://app.www.gov.cn/govdata/gov/202412/01/522296/article.html"]] },
    { id: "fracture", kind: "case", topic: "外伤分诊", title: "摔倒后疑似骨折，应该先去哪？",
      summary: "一次提问分别了解就诊路径和止痛评估。",
      paragraphs: ["虚构情景：一位成年人摔倒后手腕疼痛、肿胀，活动受限，怀疑骨折。",
        "新近外伤疑似骨折，需要尽快到急诊评估。止痛方案可由接诊医生结合伤情、身体状况及既往用药决定。"],
      sources: [["默沙东诊疗手册 · 骨折概述", "https://www.msdmanuals.cn/home/injuries-and-poisoning/fractures/overview-of-fractures"]],
      question: "骨折要挂什么科，吃什么药" },
    { id: "antibiotics", kind: "science", topic: "常见误区", title: "普通感冒为什么通常不用抗生素？",
      summary: "药物是否有用，取决于病因和适应证。",
      paragraphs: ["普通感冒由病毒引起，抗生素对致病病毒不起作用。仅凭流涕或咳嗽就自行吃抗生素，既无法治疗病毒感染，也可能带来不良反应。",
        "如果病情明显加重或出现新症状，医生可评估是否存在需要治疗的细菌感染。"],
      sources: [["美国疾控中心 · 普通感冒的处理", "https://www.cdc.gov/common-cold/treatment/"]] },
  ];

  const byId = new Map(articles.map(article => [article.id, article]));
  const dialog = document.getElementById("article-dialog");
  const list = document.getElementById("library-grid");
  const filters = document.getElementById("library-filters");
  const featured = document.getElementById("featured-articles");
  const search = document.getElementById("library-search");
  const saved = new Set();
  try {
    const items = JSON.parse(localStorage.getItem("medqa-library-saved") || "[]");
    if (Array.isArray(items)) items.filter(id => byId.has(id)).forEach(id => saved.add(id));
  } catch (_) {}
  let activeFilter = "all";
  let activeArticle;
  let previousFocus;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  function saveButton(article) {
    const button = element("button", "save-link", saved.has(article.id) ? "已收藏" : "收藏");
    button.type = "button";
    button.dataset.saveArticle = article.id;
    button.setAttribute("aria-label", button.textContent + "：" + article.title);
    button.setAttribute("aria-pressed", String(saved.has(article.id)));
    return button;
  }

  function card(article, compact = false) {
    const tile = element("article", "article-card" + (compact ? " compact" : ""));
    const category = element("span", "article-category " + article.kind, sections[article.kind]);
    const heading = element(compact ? "h3" : "h2", "article-heading", article.title);
    const detail = element("button", "read-link", "阅读全文");
    detail.type = "button";
    detail.dataset.openArticle = article.id;
    detail.setAttribute("aria-label", "阅读：" + article.title);
    const actions = element("div", "article-actions");
    actions.append(detail);
    if (!compact) actions.append(saveButton(article));
    tile.append(category, heading, element("p", "article-summary", article.summary), actions);
    return tile;
  }

  function renderLibrary() {
    const query = search.value.trim().toLocaleLowerCase();
    const results = articles.filter(article => {
      const category = activeFilter === "all" || activeFilter === article.kind ||
        (activeFilter === "saved" && saved.has(article.id));
      return category && [article.title, article.summary, article.topic, sections[article.kind]]
        .some(text => text.toLocaleLowerCase().includes(query));
    });
    list.replaceChildren(...results.map(article => card(article)));
    if (!results.length) {
      list.append(element("p", "library-empty", activeFilter === "saved" && !saved.size
        ? "还没有收藏。可以在文章卡片上选择「收藏」。" : "没找到相关内容，试试其他关键词。"));
    }
    document.getElementById("library-count").textContent = results.length + " 篇";
  }

  function renderSave() {
    const slot = document.getElementById("article-save");
    slot.replaceChildren(saveButton(activeArticle));
  }

  function openArticle(article) {
    previousFocus = document.activeElement;
    activeArticle = article;
    document.getElementById("article-type").textContent = sections[article.kind] + " · " + article.topic;
    document.getElementById("article-title").textContent = article.title;
    const body = document.getElementById("article-body");
    body.replaceChildren(...(article.paragraphs || []).map(text => element("p", "", text)));
    if (article.points) {
      const items = element("ul", "reading-points");
      items.append(...article.points.map(text => element("li", "", text)));
      body.append(items);
    }
    const sources = document.getElementById("article-sources");
    sources.replaceChildren(...article.sources.map(([label, url]) => {
      const link = element("a", "", label + " ↗");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      return link;
    }));
    document.getElementById("article-try").hidden = !article.question;
    renderSave();
    dialog.showModal();
  }

  featured.replaceChildren(...["migraine", "flu"].map(id => card(byId.get(id), true)));
  renderLibrary();
  filters.addEventListener("click", event => {
    const button = event.target.closest("[data-filter]");
    if (!button) return;
    activeFilter = button.dataset.filter;
    filters.querySelectorAll("[data-filter]").forEach(item =>
      item.setAttribute("aria-pressed", String(item === button)));
    renderLibrary();
  });
  search.addEventListener("input", renderLibrary);
  document.addEventListener("click", event => {
    const open = event.target.closest("[data-open-article]");
    if (open) openArticle(byId.get(open.dataset.openArticle));
    const save = event.target.closest("[data-save-article]");
    if (!save) return;
    const id = save.dataset.saveArticle;
    if (saved.has(id)) saved.delete(id);
    else saved.add(id);
    try { localStorage.setItem("medqa-library-saved", JSON.stringify([...saved])); } catch (_) {}
    renderLibrary();
    if (dialog.open) {
      renderSave();
      document.querySelector("#article-save button").focus();
    } else {
      list.querySelector('[data-save-article="' + id + '"]')?.focus();
    }
  });
  dialog.addEventListener("close", () => previousFocus?.focus());
  document.getElementById("article-close").onclick = () => dialog.close();
  document.getElementById("article-try").onclick = () => {
    dialog.close();
    location.hash = "#ask";
    showPanel();
    document.getElementById("q").value = activeArticle.question;
    requestAnimationFrame(() => document.getElementById("q").focus());
  };
})();
