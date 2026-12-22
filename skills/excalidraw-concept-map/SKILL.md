---
name: excalidraw-concept-map
description: Use when the learner wants the lecture's concept map drawn as an editable Excalidraw file and a PNG, from the map.json of a tutor-any-lecture unit (e.g. "draw the concept map", "Excalidraw", "概念图").
---

# Concept map drawing

The `tutor-any-lecture` command draws the map; you run it and deliver what it wrote. DIR below is the unit folder, the one that holds map.json.

## What it makes

For each view of the map, an editable Excalidraw file and a PNG of it, in the unit folder: `map-<view>.excalidraw` and `map-<view>.png`, or `map.excalidraw` and `map.png` for a map without views. The renderer owns the style, so never write Mermaid or Excalidraw JSON by hand.

## Before you render

The main skill, tutor-any-lecture, writes map.json; its nodes, verbs and views are described in [teaching](../tutor-any-lecture/references/teaching.md). When the unit has none, write it as that page says. Run `tutor-any-lecture map validate --unit DIR` and fix map.json until every check is PASS.

## Render

Run `tutor-any-lecture map render --unit DIR`, with these flags when they apply:

- `--obsidian` when the unit's output_target is obsidian: the editable files then end in `.excalidraw.md`.
- `--no-png` writes the editable file alone and needs no browser, for example in a VM.
- `--view NAME` draws that view only, to `map.excalidraw` and `map.png`.
- `--force` replaces an existing drawing: never add it once the learner may have edited the drawing.

Deliver the files the command lists in `path` or `paths`. The editable file opens in Excalidraw, or in Obsidian with its Excalidraw plugin, and the PNG in any image viewer.

- Exit 1: fix map.json as stderr says. When it says that the browser could not draw the map, rerun with `--no-png`.
- Exit 3: a drawing exists already (add `--force` only as above), there is no browser (Chrome, Chromium or Edge, or the one `CHROME_PATH` names), or the first render could not fetch its libraries, which it does once and then works offline. In the last two cases tell the learner what is missing, or rerun with `--no-png`.

## Common mistakes

- Correcting a label in the drawing's file only: correct map.json, or the next render brings the mistake back.
- Rendering again with `--force` after the learner has moved things around: their changes are lost.
