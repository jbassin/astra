"""Dagster wiring — the episode graph and its automation.

One partition per session/date in the pipeline's shared ``sessions`` set.
`session_digest` depends on linguist's `session_transcripts` and on
`session_episode_summary` (the chronicle gate), and its automation condition
(`MOUTHPIECE_STAGE`, evaluated by `mouthpiece_automation`) launches the graph once that
summary is materialized. The five assets chain on disk under
``episodes_path/<key>/`` (faerrin's `out/` disk-cache seams → asset materialization):

    session_digest → session_brief → session_script → session_audio_clips → session_episode

The live chain is paid: clean/enrich + the two-pass script spend GLM tokens
(`mouthpiece.model`), and the audio stage is paid ElevenLabs (`mouthpiece.tts-provider`).
This layer is import-/structure-tested; the per-stage logic is unit-tested via
injected seams.
"""

# No `from __future__ import annotations`: Dagster introspects the `context`/`config`
# annotations at definition time and needs the real types, not strings (scribe N.B.).
from pathlib import Path

import dagster as dg
from astra_akasha_backend.corpus import load_corpus
from astra_config import Config
from astra_lexicon import load_corrections, load_pronunciations
from astra_linguist.assets import session_episode_summary, session_transcripts
from astra_linguist.chronicle import recent_prior_entries, season_for, show_for_date
from astra_observe import get_logger, get_meter, get_tracer
from astra_ontology_being import session_overrides
from astra_pipeline_resources import (
    EXTERNAL_API_RETRY,
    AstraConfig,
    LlmResource,
    PipelinePaths,
    default_resources,
    llm_failures_final,
)
from astra_pipeline_resources.partitions import (
    SessionStage,
    follows,
    sessions,
    stage_automation,
    stage_sensor,
)
from astra_sessions import atomic_write_text, parse_transcript_name

from . import clean, linguist_io
from .assemble import assemble_episode
from .continuity import build_continuity_block
from .episodes_index import (
    EpisodeHost,
    EpisodesIndex,
    build_index,
    discover_sessions,
)
from .grounding import pages_from_corpus
from .hosts import load_hosts
from .inputs import cleaned_turns_for, read_brief
from .lint import record_script_telemetry
from .models import AudioManifest, HostConfig, Script, SessionDigest, VoiceConfig
from .producer.stage import produce_brief, script_brief_context
from .resources import TtsResource, default_tts
from .roster import build_roster_block
from .script import apply_spelling_corrections
from .script_cache import SCRIPT_CACHE_DIR, ScriptPassCache
from .session import build_episode_script
from .tts.pronunciation import unmatched_lore_terms
from .tts.provider import TtsClientError
from .tts.synth import synthesize_script

_log = get_logger("astra.mouthpiece")
_meter = get_meter("astra.mouthpiece")
# Each asset body runs inside a span so the per-call astra.llm.* cost attributes
# (set on trace.get_current_span()) have a real span to land on, and so the LLM/TTS
# stages are timed in SigNoz. Without this they were attached to a no-op span.
_tracer = get_tracer("astra.mouthpiece")
_episodes_counter = _meter.create_counter(
    "astra.mouthpiece.episodes", description="episodes produced"
)
_brief_counter = _meter.create_counter(
    "astra.mouthpiece.script.brief", description="scripts written with / without a producer brief"
)


def _config():
    from astra_ontology_config import load as load_config

    return load_config().mouthpiece


def _llm_model(cfg: Config) -> str:
    """The configured LLM for clean/enrich/script (config-single-source) — mouthpiece's
    OWN `mouthpiece.model` pin (GLM 5.3), not the shared `llm.default-model` and not the
    LiteLLMClient constant default. An empty pin falls back to the shared default."""
    return cfg.mouthpiece.model or cfg.llm.default_model


def _script_model(cfg: Config) -> str:
    """The recap script's Pass A model (`mouthpiece.script-model`, Gemini 4 Neon):
    only session_script reads it, and Pass B typesets on `_llm_model`. Empty falls back to
    `_llm_model`."""
    return cfg.mouthpiece.script_model or _llm_model(cfg)


def _out_root() -> Path:
    """`mouthpiece.episodes-path`, for the host-side catalog (the assets use their
    `pipeline_paths` resource)."""
    return Path(_config().episodes_path)


def _session_dir(root: Path, key: str) -> Path:
    d = root / key
    d.mkdir(parents=True, exist_ok=True)
    return d


def _voices(hosts: HostConfig) -> VoiceConfig:
    """The ElevenLabs voice ids from ontology-being."""
    return VoiceConfig(
        a=hosts.a.voice_id,
        b=hosts.b.voice_id,
        c=hosts.c.voice_id if hosts.c else None,
    )


def _log_unipa_lore(span: object, key: str, root: Path, pronunciations: dict[str, str]) -> None:
    """Log brief lore terms lacking an `ipa=` entry in `defs.kdl` (best-effort diagnostic)."""
    try:
        brief = read_brief(key, root=root)
    except (OSError, ValueError) as exc:
        _log.debug("mouthpiece %s: skipping un-IPA lore check (%s)", key, exc)
        return
    if brief is None or not brief.lore:
        return
    missing = unmatched_lore_terms((n.name for n in brief.lore), pronunciations)
    set_attr = getattr(span, "set_attribute", None)
    if callable(set_attr):
        set_attr("mouthpiece.unipa_lore_count", len(missing))
    if missing:
        _log.info(
            "mouthpiece %s: %d brief lore term(s) have no IPA in defs.kdl: %s",
            key,
            len(missing),
            ", ".join(missing),
        )


def _read_digest(root: Path, key: str) -> SessionDigest:
    return SessionDigest.model_validate_json((_session_dir(root, key) / "digest.json").read_text())


def _read_script(root: Path, key: str) -> Script:
    return Script.model_validate_json((_session_dir(root, key) / "script.json").read_text())


# ── the 4-asset per-session graph ────────────────────────────────────────────


def _has_transcript(key: str) -> bool:
    """A canonical transcript exists and `sessions.kdl` does not mark the session skipped."""
    if session_overrides().skipped(key):
        return False
    return linguist_io.transcript_for(key, linguist_io.TRANSCRIPT_DIR) is not None


#: When the episode graph launches for a session (``dagster/migrate_sessions.py`` reads it
#: too). The chronicle gate is the trigger on `session_episode_summary`, which also
#: materializes (as skipped) for an excluded or unmatched show; such a session has no
#: canonical transcript, so it never runs.
MOUTHPIECE_STAGE = SessionStage(
    upstream=session_episode_summary.key,
    stage=dg.AssetKey("session_digest"),
    keep=_has_transcript,
)


@dg.asset(
    partitions_def=sessions,
    automation_condition=stage_automation(MOUTHPIECE_STAGE),
    deps=[session_transcripts, session_episode_summary],
    group_name="mouthpiece",
    retry_policy=EXTERNAL_API_RETRY,
)
def session_digest(
    context: dg.AssetExecutionContext,
    astra_config: AstraConfig,
    pipeline_paths: PipelinePaths,
    llm: LlmResource,
) -> dg.MaterializeResult:
    """linguist canonical transcript → clean + enrich `SessionDigest` (Stage 2)."""
    date = context.partition_key
    with _tracer.start_as_current_span("mouthpiece.session_digest") as span:
        span.set_attribute("mouthpiece.date", date)
        tpath = linguist_io.transcript_for(date, pipeline_paths.transcripts)
        if tpath is None:
            raise FileNotFoundError(f"no linguist transcript for session {date}")
        session_id = parse_transcript_name(tpath).session_id
        turns = linguist_io.parse_canonical_transcript(tpath.read_text(encoding="utf-8"))
        with llm_failures_final():
            digest = clean.clean_session(
                llm.client("mouthpiece.session_digest"),
                session_id,
                turns,
                model=_llm_model(astra_config.get()),
            )
        atomic_write_text(
            _session_dir(pipeline_paths.episodes, date) / "digest.json",
            digest.model_dump_json(indent=2),
        )
        stats = digest.session_stats()
        span.set_attribute("mouthpiece.lines", stats.lines)
        span.set_attribute("mouthpiece.kept_lines", stats.kept_lines)
        span.set_attribute("mouthpiece.windows", stats.windows)
        span.set_attribute("mouthpiece.dropped_windows", stats.dropped_windows)
        span.set_attribute("mouthpiece.hallucination_lines", stats.hallucination_lines)
        span.set_attribute("mouthpiece.wiki_refs", len(digest.wiki_refs))
        _log.info(
            "mouthpiece cleaned %s → %d/%d lines kept (%d/%d windows dropped)",
            date,
            stats.kept_lines,
            stats.lines,
            stats.dropped_windows,
            stats.windows,
        )
        return dg.MaterializeResult(
            metadata={
                "kept_lines": stats.kept_lines,
                "lines": stats.lines,
                "session_id": session_id,
            }
        )


@dg.asset(
    partitions_def=sessions,
    automation_condition=follows(session_digest),
    deps=[session_digest],
    group_name="mouthpiece",
)
def session_brief(
    context: dg.AssetExecutionContext, pipeline_paths: PipelinePaths
) -> dg.MaterializeResult:
    """The producer brief (0035): a read-only DeepSeek RLM reads the cleaned transcript +
    the live akasha wiki, the chronicle, earlier transcripts and scripts → `brief.json`.

    NO retry policy: a ~10-minute paid RLM must not run 4× (litellm retries transient
    provider errors per call). A failed producer still materializes — with no
    `brief.json` — so `session_script` falls back to the old prompt."""
    key = context.partition_key
    with _tracer.start_as_current_span("mouthpiece.session_brief") as span:
        span.set_attribute("mouthpiece.key", key)
        meta = produce_brief(key, root=pipeline_paths.episodes)
        span.set_attribute("mouthpiece.brief.status", meta["status"])
        if meta.get("cost_usd") is not None:
            span.set_attribute("mouthpiece.brief.cost_usd", meta["cost_usd"])
        _log.info("mouthpiece brief %s → %s", key, meta["status"])
        return dg.MaterializeResult(
            metadata={k: v for k, v in meta.items() if v is not None and k != "run_dir"}
        )


@dg.asset(
    partitions_def=sessions,
    automation_condition=follows(session_digest, session_brief),
    deps=[session_digest, session_brief],
    group_name="mouthpiece",
    retry_policy=EXTERNAL_API_RETRY,
)
def session_script(
    context: dg.AssetExecutionContext,
    astra_config: AstraConfig,
    pipeline_paths: PipelinePaths,
    llm: LlmResource,
) -> dg.MaterializeResult:
    """digest + cleaned transcript + akasha grounding → the two-pass tavern-tone
    `Script` (Stage 3)."""
    key = context.partition_key
    root = pipeline_paths.episodes
    transcripts = pipeline_paths.transcripts
    with _tracer.start_as_current_span("mouthpiece.session_script") as span:
        span.set_attribute("mouthpiece.key", key)
        digest = _read_digest(root, key)
        # Stage-3 re-read guard — shared with the producer (inputs.py).
        cleaned_turns = cleaned_turns_for(key, digest, transcript_dir=transcripts)
        pages = pages_from_corpus(load_corpus(pipeline_paths.akasha_content))
        hosts = load_hosts()
        # Recap continuity (0021 Change B): prior episodes + best-effort season arc of THIS
        # show. The ordering gate guarantees this session's episode (and so 1..N-1) exists;
        # a carve-out (excluded/unmatched → show is None) simply yields no continuity.
        show = show_for_date(key, transcript_dir=transcripts)
        prior = (
            recent_prior_entries(
                key, show.slug, limit=6, episodes_dir=pipeline_paths.chronicle_episodes
            )
            if show
            else []
        )
        season = season_for(key, show.slug, seasons_path=pipeline_paths.seasons) if show else None
        continuity_block = build_continuity_block(prior, season)
        # Deterministic character roster — same best-effort posture as
        # continuity: an unmatched/excluded show yields no roster block, not an error.
        roster_block = build_roster_block(show.slug) if show else ""
        # Producer brief replaces wiki+continuity, snaps midpoint split, and aids titling.
        brief_block, brief_outcome, midpoint_line_ids, brief_title_ctx = script_brief_context(
            key, hosts, root=root
        )
        title_context = "\n".join(
            p for p in (f"Synopsis: {digest.synopsis}", brief_title_ctx) if p.strip()
        )
        span.set_attribute("mouthpiece.script.brief", "used" if brief_block else "fallback")
        _brief_counter.add(1, {"outcome": brief_outcome})
        pass_cache = ScriptPassCache(_session_dir(root, key) / SCRIPT_CACHE_DIR)
        with llm_failures_final():
            script = build_episode_script(
                llm.client("mouthpiece.session_script"),
                digest,
                cleaned_turns,
                pages,
                hosts,
                roster_block=roster_block,
                continuity_block=continuity_block,
                model=_script_model(astra_config.get()),
                dress_model=_llm_model(astra_config.get()),
                brief_block=brief_block,
                cache=pass_cache,
                midpoint_line_ids=midpoint_line_ids or None,
                title_context=title_context,
            )
        script = apply_spelling_corrections(script, load_corrections())
        for name, count in pass_cache.counts.items():
            span.set_attribute(f"mouthpiece.script.{name}", count)
        span.set_attribute("mouthpiece.continuity_episodes", len(prior))
        span.set_attribute("mouthpiece.continuity_chars", len(continuity_block))
        span.set_attribute("mouthpiece.cleaned_lines", len(cleaned_turns))
        atomic_write_text(_session_dir(root, key) / "script.json", script.model_dump_json(indent=2))
        pass_cache.clear()
        return dg.MaterializeResult(metadata=record_script_telemetry(span, _log, key, script))


@dg.asset(
    partitions_def=sessions,
    automation_condition=follows(session_script),
    deps=[session_script],
    group_name="mouthpiece",
    retry_policy=EXTERNAL_API_RETRY,
)
def session_audio_clips(
    context: dg.AssetExecutionContext, pipeline_paths: PipelinePaths, tts: TtsResource
) -> dg.MaterializeResult:
    """Script → TTS clips + manifest (Stage 4; ElevenLabs / mock).

    The dialogue path inlines the IPA of every `defs.kdl` entry that has one."""
    key = context.partition_key
    root = pipeline_paths.episodes
    with _tracer.start_as_current_span("mouthpiece.session_audio_clips") as span:
        span.set_attribute("mouthpiece.key", key)
        script = _read_script(root, key)
        hosts = load_hosts()
        pronunciations = load_pronunciations()
        span.set_attribute("mouthpiece.pronunciations", len(pronunciations))
        _log_unipa_lore(span, key, root, pronunciations)
        provider = tts.build()
        span.set_attribute("mouthpiece.tts_provider", tts.provider)
        try:
            manifest = synthesize_script(
                script,
                provider=provider,
                voices=_voices(hosts),
                out_dir=_session_dir(root, key),
                pronunciations=pronunciations,
            )
        except TtsClientError as err:
            # A 4xx is deterministic: the RetryPolicy would re-render (and re-bill) every
            # chunk before the bad one, then hit the same rejection — fail once, loudly.
            span.record_exception(err)
            raise dg.Failure(description=str(err), allow_retries=False) from err
        atomic_write_text(
            _session_dir(root, key) / "manifest.json", manifest.model_dump_json(indent=2)
        )
        span.set_attribute("mouthpiece.clips", len(manifest.clips))
        span.set_attribute("mouthpiece.mode", manifest.mode)
        _log.info(
            "mouthpiece synthesized %s → %d clips (%s)", key, len(manifest.clips), manifest.mode
        )
        return dg.MaterializeResult(
            metadata={
                "clips": len(manifest.clips),
                "mode": manifest.mode,
                "pronunciations": len(pronunciations),
            }
        )


@dg.asset(
    partitions_def=sessions,
    automation_condition=follows(session_audio_clips),
    deps=[session_audio_clips],
    group_name="mouthpiece",
)
def session_episode(
    context: dg.AssetExecutionContext, pipeline_paths: PipelinePaths
) -> dg.MaterializeResult:
    """Clips → `episode.mp3` + `transcript.md` (Stage 5; ffmpeg concat + loudnorm)."""
    key = context.partition_key
    root = pipeline_paths.episodes
    with _tracer.start_as_current_span("mouthpiece.session_episode") as span:
        span.set_attribute("mouthpiece.key", key)
        script = _read_script(root, key)
        sdir = _session_dir(root, key)
        manifest = AudioManifest.model_validate_json((sdir / "manifest.json").read_text())
        brief_file = sdir / "brief.json"
        brief_data = None
        if brief_file.is_file():
            import json

            try:
                brief_data = json.loads(brief_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                brief_data = None
        episode, transcript = assemble_episode(
            manifest, script, out_dir=sdir, brief_data=brief_data
        )
        # Publish sentinel: a flat, gitignored marker at the episodes root, bind-mounted to
        # the host, where the linguist-commit.path unit watches it (systemd path units are
        # not recursive, so a write inside the session dir can't trigger anything itself).
        atomic_write_text(root / ".last-rendered", key)
        _episodes_counter.add(1)
        _log.info("mouthpiece produced episode %s: %s", key, episode.name)
        return dg.MaterializeResult(
            metadata={"episode": str(episode), "transcript": str(transcript)}
        )


# ── the cross-episode catalog ────────────────────────────────────────────────


def _episode_hosts() -> dict[str, EpisodeHost]:
    """The current-roster persona block (A=Bram, B=Maeve, C=Nell) from ontology-being,
    used as the FALLBACK host block in build_index. Each episode normally carries its own
    stored hosts (so earlier rosters keep theirs); this covers a script that omits hosts
    entirely."""
    h = load_hosts()
    out = {
        "A": EpisodeHost(name=h.a.name, persona=h.a.persona),
        "B": EpisodeHost(name=h.b.name, persona=h.b.persona),
    }
    if h.c is not None:
        out["C"] = EpisodeHost(name=h.c.name, persona=h.c.persona)
    return out


def _arc_maps() -> tuple[dict[str, str], dict[str, bool]]:
    """arc slug → (campaign.name, campaign.main) from ontology-being (the arc title
    truth)."""
    from astra_ontology_being import load as load_being

    being = load_being()
    return (
        {c.slug: c.name for c in being.campaigns},
        {c.slug: c.main for c in being.campaigns},
    )


def build_episodes_index(root: Path | None = None) -> EpisodesIndex:
    """The cross-episode catalog over a corpus dir, built on the host by the snapshot
    publisher (``publish.py``): discover sessions + ontology arc/host maps → sorted,
    deduped index. Defaults to the configured episodes path."""
    sessions = discover_sessions(root or _out_root())
    arc_titles, arc_main = _arc_maps()
    return build_index(sessions, arc_titles=arc_titles, arc_main=arc_main, hosts=_episode_hosts())


# ── automation: linguist → mouthpiece ────────────────────────────────────────

mouthpiece_automation = stage_sensor(
    "mouthpiece_automation",
    [session_digest, session_brief, session_script, session_audio_clips, session_episode],
    description=(
        "Runs the paid episode graph (digest → brief → script → audio clips → episode) for "
        "each session whose session_episode_summary was newly materialized, has a canonical "
        "transcript, and was never tried by mouthpiece. Stop it to pause mouthpiece launches."
    ),
)


defs = dg.Definitions(
    assets=[
        session_digest,
        session_brief,
        session_script,
        session_audio_clips,
        session_episode,
    ],
    sensors=[mouthpiece_automation],
    resources={**default_resources(), "tts": default_tts()},
)
