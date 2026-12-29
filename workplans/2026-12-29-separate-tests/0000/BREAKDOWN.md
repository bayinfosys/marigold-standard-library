# Breakdown

1. tests/python and tests/sql, with standin.py for the models and
   pytest.ini for the root.
2. tests/python.sh, tests/sql.sh and tests/docker.sh; compose.yaml.
3. workplans/config.toml, .github/workflows/publish.yaml and README.md.
4. tests/run.sh runs both, since the hook of the last workplan calls it
   on this patch.
