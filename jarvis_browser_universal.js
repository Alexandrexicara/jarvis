(() => {
  "use strict";
  const BRIDGE = "http://127.0.0.1:8765";

  async function call(path, data = {}) {
    const response = await fetch(BRIDGE + path, {
      method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify(data)
    });
    const result = await response.json();
    if (!response.ok || !result.success) throw new Error(result.error || result.message || "Falha no navegador");
    return result;
  }

  window.JARVIS_BROWSER = {
    open: url => call("/open", {url}),
    google: query => call("/open", {url:"https://www.google.com/search?q="+encodeURIComponent(query)}),
    youtube: query => call("/open", {url:query ? "https://www.youtube.com/results?search_query="+encodeURIComponent(query) : "https://www.youtube.com"}),
    back: () => call("/back"),
    forward: () => call("/forward"),
    reload: () => call("/reload"),
    inspect: max_chars => call("/inspect", {max_chars}),
    click: text => call("/click-text", {text}),
    clickTarget: (target, by="text") => call("/click", {target,by}),
    fill: (target,value,by="label") => call("/fill", {target,value,by}),
    select: (target,value,by="label") => call("/select", {target,value,by}),
    check: (target,checked=true,by="label") => call("/check", {target,checked,by}),
    press: key => call("/press", {key}),
    type: text => call("/type", {text}),
    screenshot: full_page => call("/screenshot", {full_page:!!full_page}),
    submit: (confirmed,selector="form") => call("/submit", {confirmed:confirmed===true,selector})
  };
  console.log("JARVIS Browser Universal carregado.");
})();
