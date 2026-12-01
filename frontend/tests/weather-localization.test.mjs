import test from 'node:test';
import assert from 'node:assert/strict';
import weather from '../src/weatherLocale.json' with { type: 'json' };
import translations from '../src/dailyLocale.json' with { type: 'json' };
import { weatherDisplay, weatherSource, weatherOptions } from '../src/weatherLocale.js';

const languages = ['ru', 'sr', 'kk', 'uz', 'tg', 'ky'];
test('weather translations round-trip without modifying saved custom text', () => {
  for (const lang of languages) {
    for (const [source, variants] of Object.entries(weather)) {
      assert.ok(variants[lang], `${source} ${lang}`);
      const label = weatherDisplay(source, lang);
      assert.equal(weatherSource(label, lang, source), source);
      assert.equal(weatherSource(label, lang, null), source);
    }
    assert.equal(weatherDisplay('особые условия', lang), 'особые условия');
    assert.equal(weatherSource('особые условия', lang, 'особые условия'), 'особые условия');
    assert.equal(weatherSource('другая погода', lang, 'особые условия'), 'другая погода');
    assert.equal(weatherSource('', lang, 'дождь'), '');
    for (const option of weatherOptions) assert.ok(weather[option]?.[lang]);
  }
});

test('new rollcall and assistant messages have matching placeholders for each language', () => {
  const prefixes = ['report.next', 'stage.', 'assistant.', 'rollcall.', 'weather.'];
  const required = Object.keys(translations.ru).filter((key) => prefixes.some((p) => key.startsWith(p)));
  assert.ok(required.length > 30);
  for (const key of required) {
    const vars = (s) => [...s.matchAll(/\{([^}]+)\}/g)].map((m) => m[1]).sort();
    for (const lang of languages) {
      assert.ok(translations[lang][key], `${lang}: ${key}`);
      assert.deepEqual(vars(translations[lang][key]), vars(translations.ru[key]), `${lang}: ${key}`);
    }
  }
});
