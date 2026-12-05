# Report output convention

Newly generated NovelScope reports use the configured shared output directory (the current local default is outside the repository).
Use `reports_config.report_path()` for stable named outputs and
`reports_config.timestamped_report_path()` for dated, non-overwriting deliverables.
Set `NOVELSCOPE_REPORT_DIR` to override the default. Callers may still pass an
explicit absolute path when needed. This convention applies to reports only;
databases, raw collected data, and ordinary runtime logs stay in their existing
project locations. Historical artifacts are not moved automatically.
