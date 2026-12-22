"""NRPS-Teilnehmerliste (LTI Names and Role Provisioning Services) für Deep-Linking-Aufträge.

Zweck: In der Fortschrittsmatrix sollen Kursmitglieder ohne bisherigen Start als
„nicht begonnen" erscheinen. Datenminimierung: Es werden nur die LTI-Pseudonyme
(HMAC wie beim Launch) der Kursmitglieder berechnet und nur innerhalb des Requests
verwendet — nichts wird in der Datenbank gespeichert. Moodle-`sub` ist die Moodle-user_id,
dieselbe Kennung liefert der NRPS-Dienst als `user_id`.

Token: OAuth2 client_credentials gegen den Token-Endpunkt der Plattform (token_url +
client_secret aus LTI_PLATFORMS). Antworten werden 60 s im Arbeitsspeicher gecacht.
Ohne Konfiguration (token_url/client_secret/memberships_url) ist NRPS einfach aus."""

from __future__ import annotations

import logging
import re
import time
from urllib.parse import urljoin, urlsplit

import httpx

from classroom_core.config import NRPS_DEFAULT_SCOPE, Settings, school_year
from classroom_core.lti_core import pseudonym

LOG = logging.getLogger("online-material.classroom.nrps")

LEARNER_ROLE = "http://purl.imsglobal.org/vocab/lis/v2/membership#Learner"
NRPS_MEDIA = "application/vnd.ims.lti-nrps.v2.membershipcontainer+json"
TOKEN_TTL = 300
CACHE_TTL = 60
MAX_PAGES = 50


def _origin(url):
    try:
        target = urlsplit(url)
        port = target.port
    except (TypeError, ValueError):
        return None
    if (target.scheme not in ("http", "https") or not target.hostname
            or target.username or target.password):
        return None
    return target.scheme, target.hostname.lower(), port or (443 if target.scheme == "https" else 80)


def _next_link(response):
    headers = getattr(response, "headers", {}) or {}
    link = headers.get("Link") or headers.get("link") or ""
    for target, params in re.findall(r"<([^>]+)>([^<]*)", link):
        if re.search(r";\s*rel\s*=\s*(?:\"next\"|next)(?:\s*;|\s*$)", params, re.I):
            return target
    return None


class NrpsCache:
    """Token- und Mitgliedschafts-Cache (nur im Arbeitsspeicher)."""

    def __init__(self, client=None):
        self._client = client or httpx.Client(timeout=5.0)
        self._tokens: dict[str, tuple[float, str]] = {}
        self._members: dict[str, tuple[float, frozenset]] = {}

    def _http(self):
        return self._client

    def token(self, settings: Settings, platform) -> str | None:
        if not (platform.token_url and platform.client_secret):
            return None
        now = time.time()
        hit = self._tokens.get(platform.issuer)
        if hit and hit[0] > now:
            return hit[1]
        try:
            res = self._http().post(platform.token_url, data={
                "grant_type": "client_credentials",
                "client_id": platform.client_id,
                "client_secret": platform.client_secret,
                "scope": platform.nrps_scope or NRPS_DEFAULT_SCOPE,
            })
        except httpx.HTTPError:
            LOG.warning("nrps token request failed: iss=%s", platform.issuer)
            return None
        if res.status_code != 200:
            LOG.warning("nrps token http %s: iss=%s", res.status_code, platform.issuer)
            return None
        access = str((res.json() or {}).get("access_token") or "")
        if not access:
            return None
        self._tokens[platform.issuer] = (now + TOKEN_TTL - 30, access)
        return access

    def lerne_pseudonyme(self, settings: Settings, platform, *, memberships_url: str,
                         deployment_id: str, context_id: str) -> frozenset | None:
        """Menge der LTI-Pseudonyme aller Learner des Kurses — oder None bei Fehler."""
        now = time.time()
        key = f"{platform.issuer}\x1f{deployment_id}\x1f{context_id}\x1f{memberships_url}"
        hit = self._members.get(key)
        if hit and hit[0] > now:
            return hit[1]
        token = self.token(settings, platform)
        salt = settings.lti_salt(school_year())
        if not token or not salt:
            return None
        origin = _origin(memberships_url)
        if origin is None:
            return None
        url = memberships_url
        seen = set()
        out = set()
        for _ in range(MAX_PAGES):
            if url in seen:
                LOG.warning("nrps pagination loop: iss=%s", platform.issuer)
                return None
            seen.add(url)
            try:
                res = self._http().get(url, headers={
                    "Authorization": f"Bearer {token}", "Accept": NRPS_MEDIA})
            except httpx.HTTPError:
                LOG.warning("nrps members request failed: iss=%s", platform.issuer)
                return None
            if res.status_code != 200:
                LOG.warning("nrps members http %s: iss=%s", res.status_code, platform.issuer)
                return None
            try:
                payload = res.json() or {}
            except ValueError:
                return None
            if not isinstance(payload, dict):
                return None
            members = payload.get("members") or []
            if not isinstance(members, list):
                return None
            for m in members:
                if not isinstance(m, dict):
                    continue
                roles = {str(r) for r in (m.get("roles") or [])}
                user_id = m.get("user_id")
                if user_id and LEARNER_ROLE in roles:
                    out.add(pseudonym(salt=salt, issuer=platform.issuer, deployment_id=deployment_id,
                                     context_id=context_id, subject=str(user_id)))
            candidate = payload.get("nextPage") or _next_link(res)
            if not candidate:
                break
            if not isinstance(candidate, str):
                return None
            url = urljoin(url, candidate)
            if _origin(url) != origin:
                LOG.warning("nrps pagination cross-origin blocked: iss=%s", platform.issuer)
                return None
        else:
            LOG.warning("nrps pagination limit exceeded: iss=%s", platform.issuer)
            return None
        ergebnis = frozenset(out)
        self._members[key] = (now + CACHE_TTL, ergebnis)
        return ergebnis


def lti_pseudonyme_set(settings: Settings, auftrag: dict, cache: NrpsCache | None = None) -> frozenset | None:
    """Pseudonyme aller Kurs-Learner für einen Deep-Linking-Auftrag, oder None (NRPS aus/
    nicht konfiguriert/Fehler)."""
    url = auftrag.get("lti_memberships_url")
    iss = auftrag.get("lti_iss")
    if not url or not iss:
        return None
    platform = settings.platform(iss)
    if platform is None:
        return None
    cache = cache or NrpsCache()
    return cache.lerne_pseudonyme(settings, platform, memberships_url=url,
                                  deployment_id=auftrag.get("lti_deployment") or "",
                                  context_id=auftrag.get("lti_context") or "")
