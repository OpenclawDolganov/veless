import weather from './weatherLocale.json' with { type: 'json' };

// Known server values are translated for display; arbitrary user text remains intact.
export function weatherDisplay(value, language) {
  return weather[value]?.[language] ?? value ?? '';
}

export function weatherSource(value, language, previous) {
  const trimmed = value.trim();
  // Focusing and leaving the field must never rewrite stored weather.
  if (trimmed === weatherDisplay(previous, language)) return previous || '';
  const source = Object.keys(weather).find((key) => weather[key][language] === trimmed);
  return source ?? trimmed;
}

export const weatherOptions = ['ясно', 'облачно', 'пасмурно', 'дождь', 'снег', 'ветер', 'гололёд', 'туман'];
