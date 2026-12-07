extends RefCounted
## The indexed-mode substitution report for cel.put_image (moved out of commands/pixels.gd
## unchanged, to keep that file under 400 lines). Reads two images; changes nothing.

const MAX_REMAPPED_ENTRIES := 16


## Colours the palette substituted (indexed mode): {count, entries: [{from, to, count}]}, the
## 16 most frequent substitutions first. Empty when `written` is what was asked for.
static func remaps(wanted: Image, written: Image) -> Dictionary:
	var dw := wanted.get_data()
	var dg := written.get_data()
	var tally := {}
	var count := 0
	if dw != dg:
		for i in range(0, dw.size(), 4):
			if dw[i + 3] == 0 and dg[i + 3] == 0:
				continue
			var from := "#" + dw.slice(i, i + 4).hex_encode()
			var to := "#" + dg.slice(i, i + 4).hex_encode()
			if from != to:
				count += 1
				tally[from + to] = tally.get(from + to, 0) + 1
	var entries := []
	for pair: String in tally:  # "#rrggbbaa#rrggbbaa"
		entries.append({"from": pair.substr(0, 9), "to": pair.substr(9), "count": tally[pair]})
	entries.sort_custom(func(p: Dictionary, q: Dictionary) -> bool: return p["count"] > q["count"])
	return {"count": count, "entries": entries.slice(0, MAX_REMAPPED_ENTRIES)}
