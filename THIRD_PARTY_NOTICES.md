# Third-party notices

This project is licensed under the MIT License (see `LICENSE`). It contains code ported from, or
closely mirroring, the two works below. Their notices follow.

## Pixelorama

Pixelorama, Copyright (c) 2019-present Orama Interactive and contributors, MIT License.
<https://github.com/Orama-Interactive/Pixelorama>

Ported or mirrored from Pixelorama v1.2.4 (each place names the Pixelorama function in a comment
beginning "Port of", "Mirrors" or "as ... does"):

- `src/pixelorama_mcp/raster.py`: `_ellipse_outline` (port of `DrawingAlgos.get_ellipse_points`)
  and `_ellipse_fill_points` (port of the filling pass of
  `DrawingAlgos.get_ellipse_points_filled`).
- `extension/src/Extensions/ClaudeBridge/commands/frames.gd`: the animation-tag shifting in
  `_tags_after_removal` (port of the tag loop in `AnimationTimeline.delete_frames`), `_duplicate`
  (mirrors `AnimationTimeline.copy_frames`) and `_move` (mirrors `FrameButton._drop_data`), and,
  more loosely, `_add` (`AnimationTimeline.add_frame`), `_remove` (`AnimationTimeline.delete_frames`)
  and `_set_duration` (`FrameProperties._on_FrameProperties_confirmed`).
- `extension/src/Extensions/ClaudeBridge/commands/files.gd`: `_new` (`CreateNewImage._on_confirmed`),
  `_open_image` (`OpenSave.open_image_as_new_tab` and `set_new_imported_tab`) and `_save_failed`
  (undoes what `OpenSave.save_pxo_file` changes).
- `extension/src/Extensions/ClaudeBridge/commands/palette.gd`: `_create`
  (`Palettes.create_new_palette` and `Palettes.undo_redo_add_palette`) and `_set_color_mode`
  (`TopMenuContainer._color_mode_submenu_id_pressed`).
- `extension/src/Extensions/ClaudeBridge/commands/selection.gd`: `_set_rect`
  (`ExtensionsApi.SelectionAPI.select_rect`), `_clear` (`SelectionNode.clear_selection`),
  `_invert` (`SelectionNode.invert`) and `_commit` (`SelectionNode.commit_undo`).
- `extension/src/Extensions/ClaudeBridge/commands/layers.gd`: `_add` (`AnimationTimeline.add_layer`),
  `_remove` (`AnimationTimeline._on_RemoveLayer_pressed`), `_move` (`LayerMainButton._drop_data`)
  and `_set_props` (the property actions of `LayerButton` and `AnimationTimeline`).

```
MIT License

Copyright (c) 2019-present Orama Interactive and contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## aimg_io (AImgIO)

AImgIO by 20kdc, the animated-image add-on Pixelorama ships in `addons/aimg_io`, released into
the public domain under the Unlicense, which places no conditions on copying or adapting it.

`extension/src/Extensions/ClaudeBridge/commands/export.gd` `_apng` is a close adaptation of
`AImgIOAPNGExporter.export_animation` (it also calls that exporter's `write_delay` and
`write_padded_lines` at run time, from Pixelorama's own copy).

```
This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or
distribute this software, either in source code form or as a compiled
binary, for any purpose, commercial or non-commercial, and by any
means.

In jurisdictions that recognize copyright laws, the author or authors
of this software dedicate any and all copyright interest in the
software to the public domain. We make this dedication for the benefit
of the public at large and to the detriment of our heirs and
successors. We intend this dedication to be an overt act of
relinquishment in perpetuity of all present and future rights to this
software under copyright law.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS BE LIABLE FOR ANY CLAIM, DAMAGES OR
OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,
ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
OTHER DEALINGS IN THE SOFTWARE.

For more information, please refer to <http://unlicense.org>
```
