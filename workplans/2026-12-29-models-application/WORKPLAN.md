# Workplan 2026-12-29-models-application: models application

The first application of the standard library, and the registry that
publishes it.

## Goal

An agent finds a model on the host, learns what it takes, sends it work
and collects the result, through the `models` application.

## Context

- Marigold offers a running application's operations to agents at
  `/mcp`, and wraps applications only. Models reach agents through an
  application like any other.
- The platform serves every model at `/models/{type}/{name}`, with the
  JSON Schema of its input, and results at `/outputs/{id}`. Both need
  marigold 0.9.0.

## Findings

- Nothing in the application names a model type outside its docstrings,
  so a type added to the platform needs no change here.
- An archive holds everything in an application's folder. Tests kept at
  the root of the repository stay out of it.

## Decisions

1. Four operations serve every model type. One tool per type would fill
   a small model's context.
2. `result` waits up to 20 seconds. The platform's API answers at once
   and never waits; an agent told "not yet" would spend its turns asking.
3. An image is returned as an image. Audio and video are returned as an
   address on the platform, since `/mcp` carries neither.
4. Each application is tested through its own HTTP API, against a
   stand-in for the platform. Tests of `/mcp` belong to marigold.

## Tasks

0000  The models application
0001  Tests, and the registry

## Dropped
