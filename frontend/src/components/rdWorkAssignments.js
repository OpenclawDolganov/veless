const LEGACY_OPTIONS = { spec_concrete: 'concrete_work_id', spec_rebar: 'rebar_work_id' };

export function hasWorkAssignment(source, options) {
  const selected = options.work_bindings[source.id] || [];
  const legacy = options[LEGACY_OPTIONS[source.kind]];
  return source.work_ids.some((id) => selected.includes(id) || (Number(source.quantity) > 0 && id === Number(legacy)));
}
