# -*- coding: utf-8 -*-
"""Ferramentas estruturadas de navegador para o loop agente do JARVIS."""
from __future__ import annotations
import base64
from typing import Any, Dict
from browser_controller import BrowserController

class BrowserAgentTools:
    """Reaproveita o Playwright existente; não chama modelo nem API paga."""
    def __init__(self, browser: BrowserController):
        self.browser = browser

    def _page(self):
        self.browser._ensure()
        if self.browser._page is None:
            raise RuntimeError("Nenhuma aba ativa. Abra um endereço primeiro.")
        return self.browser._page

    @staticmethod
    def _ok(message: str, **data) -> Dict[str, Any]:
        return {"success": True, "message": message, **data}

    @staticmethod
    def _fail(message: str) -> Dict[str, Any]:
        return {"success": False, "message": message}

    def inspect_page(self, max_chars: int = 12000):
        page = self._page()
        limit = max(1000, min(int(max_chars), 30000))
        try:
            data = page.evaluate("""() => {
              const clean = s => (s || '').replace(/\\s+/g, ' ').trim();
              const visible = el => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
              const controls = [...document.querySelectorAll('a,button,input,textarea,select,[role="button"]')]
                .filter(visible).slice(0, 150).map((el, i) => ({
                  index:i, tag:el.tagName.toLowerCase(), role:el.getAttribute('role')||'',
                  text:clean(el.innerText||el.getAttribute('aria-label')||el.value||el.placeholder),
                  type:el.getAttribute('type')||'', name:el.getAttribute('name')||'',
                  placeholder:el.getAttribute('placeholder')||'', href:el.tagName==='A'?el.href:''
                }));
              return {title:document.title,url:location.href,
                text:clean(document.body?document.body.innerText:'').slice(0,30000),controls};
            }""")
            data["text"] = data.get("text", "")[:limit]
            return self._ok("Página inspecionada; nenhum controle foi acionado.", **data)
        except Exception as exc:
            return self._fail(f"Falha ao inspecionar a página: {exc}")

    def fill(self, target: str, value: str, by: str = "label"):
        page = self._page()
        target = str(target or "").strip()
        if not target: return self._fail("Informe como localizar o campo.")
        try:
            if by == "label": loc = page.get_by_label(target, exact=False).first
            elif by == "placeholder": loc = page.get_by_placeholder(target, exact=False).first
            elif by == "name": loc = page.locator('[name="' + target.replace('"','') + '"]').first
            elif by == "css": loc = page.locator(target).first
            else: return self._fail("by deve ser label, placeholder, name ou css.")
            loc.fill(str(value))
            return self._ok("Campo preenchido.", target=target, by=by, url=page.url)
        except Exception as exc: return self._fail(f"Não foi possível preencher '{target}': {exc}")

    def select(self, target: str, value: str, by: str = "label"):
        page = self._page()
        try:
            loc = page.get_by_label(target, exact=False).first if by == "label" else page.locator(target).first
            loc.select_option(label=value)
            return self._ok("Opção selecionada.", target=target, value=value, url=page.url)
        except Exception as exc: return self._fail(f"Não foi possível selecionar a opção: {exc}")

    def check(self, target: str, checked: bool = True, by: str = "label"):
        page = self._page()
        try:
            loc = page.get_by_label(target, exact=False).first if by == "label" else page.locator(target).first
            loc.set_checked(bool(checked))
            return self._ok("Caixa de seleção atualizada.", target=target, checked=bool(checked))
        except Exception as exc: return self._fail(f"Não foi possível alterar a caixa: {exc}")

    def click(self, target: str, by: str = "text"):
        page = self._page()
        try:
            if by == "text": loc = page.get_by_text(target, exact=False).first
            elif by == "role": loc = page.get_by_role(target)
            elif by == "css": loc = page.locator(target).first
            else: return self._fail("by deve ser text, role ou css.")
            loc.click()
            return self._ok("Elemento clicado.", target=target, url=page.url, title=page.title())
        except Exception as exc: return self._fail(f"Não foi possível clicar: {exc}")

    def press(self, key: str):
        try:
            self._page().keyboard.press(str(key))
            return self._ok("Tecla enviada.", key=key)
        except Exception as exc: return self._fail(f"Não foi possível enviar a tecla: {exc}")

    def screenshot(self, full_page: bool = False):
        try:
            raw = self._page().screenshot(full_page=bool(full_page), type="png")
            return self._ok("Captura obtida.", image_base64=base64.b64encode(raw).decode("ascii"), mime_type="image/png")
        except Exception as exc: return self._fail(f"Não foi possível capturar a tela: {exc}")

    def submit(self, confirmed: bool = False, selector: str = "form"):
        if confirmed is not True:
            return self._fail("Envio bloqueado. Mostre o resumo ao usuário e solicite confirmação explícita.")
        page = self._page()
        try:
            page.locator(selector).first.evaluate("(el) => el.requestSubmit()")
            try: page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception: pass
            return self._ok("Formulário enviado após confirmação.", url=page.url, title=page.title())
        except Exception as exc: return self._fail(f"Não foi possível enviar o formulário: {exc}")

    def tool_schemas(self):
        return [
          {"name":"browser_inspect_page","description":"Ler texto, URL e controles da página; não executa ações.","parameters":{"max_chars":"integer"}},
          {"name":"browser_fill","description":"Preencher campo por label, placeholder, name ou CSS.","parameters":{"target":"string","value":"string","by":"label|placeholder|name|css"}},
          {"name":"browser_select","description":"Selecionar opção de menu.","parameters":{"target":"string","value":"string","by":"label|css"}},
          {"name":"browser_check","description":"Marcar/desmarcar checkbox.","parameters":{"target":"string","checked":"boolean","by":"label|css"}},
          {"name":"browser_click","description":"Clicar por texto, role ou CSS.","parameters":{"target":"string","by":"text|role|css"}},
          {"name":"browser_press","description":"Enviar tecla.","parameters":{"key":"string"}},
          {"name":"browser_screenshot","description":"Capturar tela para inspeção visual.","parameters":{"full_page":"boolean"}},
          {"name":"browser_submit","description":"Enviar formulário somente após confirmação explícita.","parameters":{"confirmed":"boolean","selector":"string"}}
        ]
