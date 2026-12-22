#!/usr/bin/env python3
"""Verificador offline de contenido y recursos del README de perfil."""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
MARKDOWN_LINK = re.compile(r'(!?)\[([^\]]*)\]\(([^\s)]+)(?:\s+"[^"]*")?\)')
MAX_README_BYTES = 16_384
MAX_IMAGES = 24
MAX_EXTERNAL_BADGES = 14
MAX_SVG_BYTES = 32_768
MAX_ASSET_BYTES = 131_072
MAX_SVG_ELEMENTS = 256
MAX_SVG_DEPTH = 32
SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_TAGS = frozenset("svg title desc defs g circle rect path text stop linearGradient filter feGaussianBlur mask style".split())
FALLBACK_ASSETS = frozenset({
    "assets/projects/openradio.svg",
    "assets/projects/futo-themes.svg",
})
# Deliberately narrow CSS contract: one finite, accessible brand animation.
BRAND_CSS = """
    .glint {
      opacity: 0;
      animation: sweep 6s cubic-bezier(.3,0,.7,1) 1;
    }
    @keyframes sweep {
      0%,64% { opacity:0; transform:translateX(0px); }
      66% { opacity:.72; transform:translateX(10px); }
      86% { opacity:.72; transform:translateX(1270px); }
      88%,100% { opacity:0; transform:translateX(1270px); }
    }
    @media (prefers-reduced-motion: reduce) {
      .glint { animation:none; opacity:0; }
    }
  """

SVG_BAD_TAG = re.compile(r"<\s*(?:animate|animateTransform|animateMotion|set|script|foreignObject)\b", re.I)
SVG_REMOTE_REF = re.compile(r"(?:href|src)\s*=\s*['\"](?:https?:|//|data:)", re.I)
SVG_EVENT = re.compile(r"\bon[a-z]+\s*=", re.I)
SVG_CSS_REMOTE = re.compile(r"(?:@import|url\s*\(\s*['\"]?(?:https?:|//|data:))", re.I)



MAX_APPROVED_SCREENSHOTS = 4
APPROVED_IMAGE_PATHS = {
    "Radio-Escucha": {
        "fastlane/metadata/android/es-ES/images/phoneScreenshots/1.jpg",
        "fastlane/metadata/android/es-ES/images/phoneScreenshots/3.jpg",
    },
    "futo-keyboard-themes": {
        "docs/images/aurora-prism-hyperglass-3d-preview.jpg",
        "docs/images/obsidian-3d-tactile-preview.jpg",
    },
}


def allowed_project_image(target: str) -> bool:
    """Admite solo capturas públicas reales con commit SHA completo y rutas conocidas."""
    parts = urlsplit(target)
    if (parts.scheme != "https" or parts.hostname != "raw.githubusercontent.com"
            or parts.port is not None or parts.username or parts.password
            or parts.query or parts.fragment):
        return False
    segments = parts.path.lstrip("/").split("/")
    if len(segments) < 5 or segments[0] != "latanvillegas":
        return False
    repo, revision = segments[1:3]
    if re.fullmatch(r"[a-f0-9]{40}", revision) is None:
        return False
    return "/".join(segments[3:]) in APPROVED_IMAGE_PATHS.get(repo, set())

class HtmlLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[bool, str, str]] = []
        self.sources: list[str] = []
        self.anchors: set[str] = set()
        self.errors: list[str] = []
        self.anchor_link: int | None = None

    def add_link_text(self, label: str) -> None:
        if self.anchor_link is not None:
            image, previous, target = self.links[self.anchor_link]
            self.links[self.anchor_link] = (image, previous + " " + label, target)

    def handle_data(self, data: str) -> None:
        self.add_link_text(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.anchor_link = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "img":
            self.links.append((True, values.get("alt") or "", values.get("src") or ""))
            self.add_link_text(values.get("alt") or "")
        elif tag == "a":
            name = values.get("name")
            if name:
                if name in self.anchors:
                    self.errors.append(f"Ancla duplicada: {name}")
                self.anchors.add(name)
            if "href" in values or not name:
                self.anchor_link = len(self.links)
                self.links.append((False, "", values.get("href") or ""))
        elif tag == "source":
            self.sources.append(values.get("srcset") or "")


def allowed_badge(target: str) -> bool:
    """Solo imágenes de insignias SVG de Shields, por HTTPS y sin puertos."""
    parts = urlsplit(target)
    return (
        parts.scheme == "https"
        and parts.hostname == "img.shields.io"
        and parts.port is None
        and parts.username is None
        and parts.password is None
        and parts.path.startswith("/badge/")
        and not parts.path.lower().endswith(".gif")
    )


def checked_url(target: str):
    if any(ord(char) < 32 or ord(char) == 127 for char in target):
        raise ValueError("URL con caracteres de control")
    parts = urlsplit(target)
    _ = parts.port  # Validate malformed/out-of-range ports.
    if parts.scheme == "https" and (not parts.hostname or parts.username or parts.password):
        raise ValueError("URL HTTPS inválida")
    return parts


def validate_readme(content: str, root: Path, *, check_orphans: bool = False) -> list[str]:
    """Audita calidad del perfil sin conectarse a Internet."""
    errors: list[str] = []
    if len(content.encode("utf-8")) > MAX_README_BYTES:
        return [f"README supera {MAX_README_BYTES} bytes"]
    if not re.search(r"(?m)^#\s+\S|<h1(?:\s|>)", content, re.I):
        errors.append("Falta un título H1 Markdown o HTML")

    links = [(bool(m.group(1)), m.group(2), m.group(3)) for m in MARKDOWN_LINK.finditer(content)]
    parser = HtmlLinks()
    parser.feed(content)
    parser.close()
    links.extend(parser.links)
    errors.extend(parser.errors)
    referenced: set[Path] = set()
    # Markdown ATX headings (profile uses explicit named anchors for navigation).
    anchors = set(parser.anchors)
    for heading in re.findall(r"(?m)^#{1,6} +(.+?) *#* *$", content):
        slug = re.sub(r"[^\w -]", "", heading.strip().lower()).replace(" ", "-")
        candidate, index = slug, 1
        while candidate in anchors:
            candidate = f"{slug}-{index}"
            index += 1
        anchors.add(candidate)

    image_count = 0
    remote_badges = 0
    remote_screenshots = 0
    for is_image, label, target in links:
        if not target:
            errors.append("Enlace sin destino")
            continue

        if not is_image and not label.strip():
            errors.append(f"Enlace sin texto accesible: {target}")
        target = target.strip("<>")
        try:
            parts = checked_url(target)
        except ValueError:
            errors.append(f"URL inválida: {target}")
            continue
        if is_image:
            image_count += 1
            if not label.strip():
                errors.append(f"Imagen sin texto alternativo: {target}")
            if parts.path.lower().endswith(".gif"):
                errors.append(f"Imagen GIF no permitida: {target}")
            if parts.scheme or parts.netloc:
                if allowed_badge(target):
                    remote_badges += 1
                elif allowed_project_image(target):
                    remote_screenshots += 1
                else:
                    errors.append(f"Imagen externa no permitida: {target}")

        if parts.scheme in ("https", "mailto") and not (is_image and not (allowed_badge(target) or allowed_project_image(target))):
            continue
        if parts.scheme or parts.netloc:
            errors.append(f"Esquema de URL no permitido: {target}")
            continue
        if target.startswith("#"):
            if unquote(parts.fragment) not in anchors:
                errors.append(f"Ancla interna no encontrada: {target}")
            continue

        path = unquote(parts.path)
        if not path:
            continue
        if "\x00" in path:
            errors.append(f"URL inválida: {target}")
            continue
        destination = (root / path).resolve()
        if not destination.is_relative_to(root.resolve()) or not destination.is_file():
            errors.append(f"Archivo local no encontrado o fuera del repositorio: {target}")
        else:
            referenced.add(destination)

    for source in parser.sources:
        if not source:
            errors.append("Elemento picture/source sin srcset")
            continue
        try:
            parsed = checked_url(source)
        except ValueError:
            errors.append(f"URL inválida: {source}")
            continue
        if parsed.scheme or parsed.netloc or "," in source or not parsed.path:
            errors.append(f"Fuente picture externa o múltiple no permitida: {source}")
            continue
        decoded_path = unquote(parsed.path)
        if "\x00" in decoded_path:
            errors.append(f"URL inválida: {source}")
            continue
        path = (root / decoded_path).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            errors.append(f"Fuente picture local no encontrada: {source}")
        else:
            referenced.add(path)

    if remote_screenshots > MAX_APPROVED_SCREENSHOTS:
        errors.append(f"Demasiadas capturas externas: {remote_screenshots} (máximo {MAX_APPROVED_SCREENSHOTS})")
    image_targets = {target for is_image, _, target in links if is_image}
    image_count += len(set(parser.sources) - image_targets)
    if image_count > MAX_IMAGES:
        errors.append(f"Demasiadas imágenes: {image_count} (máximo {MAX_IMAGES})")
    if remote_badges > MAX_EXTERNAL_BADGES:
        errors.append(f"Demasiados badges externos: {remote_badges} (máximo {MAX_EXTERNAL_BADGES})")

    assets = root / "assets"
    total_bytes = 0
    for asset in sorted(assets.rglob("*")) if assets.is_dir() else []:
        if not asset.is_file():
            continue
        path = asset.relative_to(root)
        if not asset.resolve().is_relative_to(root.resolve()):
            errors.append(f"Recurso fuera del repositorio: {path}")
            continue
        if check_orphans and asset.resolve() not in referenced and path.as_posix() not in FALLBACK_ASSETS:
            errors.append(f"Recurso huérfano: {path}")
        size = asset.stat().st_size
        total_bytes += size
        if asset.suffix.lower() != ".svg":
            continue
        if size > MAX_SVG_BYTES:
            errors.append(f"SVG supera límite de tamaño: {path}")
            continue
        try:
            data = asset.read_text(encoding="utf-8")
        except UnicodeError:
            errors.append(f"SVG UTF-8 inválido: {path}")
            continue
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b|<\?", data, re.I):
            errors.append(f"SVG con declaración no permitida: {path}")
            continue
        try:
            doc = ET.fromstring(data)
        except ET.ParseError:
            errors.append(f"SVG XML inválido: {path}")
            continue
        if doc.tag != SVG_NS + "svg":
            errors.append(f"No es un SVG válido: {path}")
        stack = [(doc, 1)]
        count = 0
        while stack:
            elem, depth = stack.pop()
            count += 1
            if count > MAX_SVG_ELEMENTS or depth > MAX_SVG_DEPTH:
                errors.append(f"SVG supera límite de complejidad: {path}")
                break
            tag = elem.tag.removeprefix(SVG_NS)
            if tag not in SVG_TAGS:
                errors.append(f"SVG con contenido activo/animado o no permitido: {path}: {tag}")
            if tag == "style":
                if (path.as_posix() not in ("assets/name-gradient.svg", "assets/name-gradient-dark.svg")
                        or " ".join((elem.text or "").split()) != " ".join(BRAND_CSS.split())):
                    errors.append(f"SVG CSS no autorizado: {path}")
            for name, value in elem.attrib.items():
                local_name = name.rsplit("}", 1)[-1].lower()
                if local_name.startswith("on"):
                    errors.append(f"SVG con manejadores de eventos: {path}")
                if local_name in ("href", "src") and not value.startswith("#"):
                    errors.append(f"SVG con recursos remotos o externos: {path}")
                if local_name == "style" or local_name.startswith("animation"):
                    errors.append(f"SVG CSS no autorizado: {path}")
                if "url(" in value.lower() and not re.fullmatch(r"url\(#[\w.-]+\)", value):
                    errors.append(f"SVG con recursos remotos o externos: {path}")
            stack.extend((child, depth + 1) for child in elem)
        # Retain existing defense-in-depth rules, including remote CSS.
        if SVG_BAD_TAG.search(data):
            errors.append(f"SVG con contenido activo/animado: {path}")
        if SVG_REMOTE_REF.search(data) or SVG_CSS_REMOTE.search(data):
            errors.append(f"SVG con recursos remotos: {path}")
        if SVG_EVENT.search(data):
            errors.append(f"SVG con manejadores de eventos: {path}")
    if total_bytes > MAX_ASSET_BYTES:
        errors.append(f"Recursos superan límite acumulado: {total_bytes} bytes")

    return errors


def main() -> int:
    file = ROOT / "README.md"
    if not file.is_file():
        print("ERROR: no existe README.md", file=sys.stderr)
        return 1
    errors = validate_readme(file.read_text(encoding="utf-8"), ROOT, check_orphans=True)
    if errors:
        for item in errors:
            print(f"ERROR: {item}", file=sys.stderr)
        return 1
    print("OK: presentación, enlaces locales, badges permitidos y SVG seguros")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
