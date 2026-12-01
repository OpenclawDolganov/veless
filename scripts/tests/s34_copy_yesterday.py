"""Copy a foreman's previous-day crew without changing today's entries."""
from contextlib import closing
from datetime import timedelta
from _harness import Suite, run, today


def body(s):
    day = today() - timedelta(days=200)
    previous = day - timedelta(days=1)
    with closing(s.client('prorab')) as pro, closing(s.client('shop_foreman')) as other, \
            closing(s.client('engineer')) as office, closing(s.client('admin')) as admin:
        workers = pro.get('/api/workers/search', params={'q': 'ов', 'limit': 6}).raise_for_status().json()['items']
        ids = [w['id'] for w in workers]
        pro.post('/api/reports/rollcall', json={'day': previous.isoformat(), 'shift': 'day', 'brigade': [
            {'worker_id': ids[0], 'present': True, 'hours': 3},
            {'worker_id': ids[1], 'present': True, 'hours': 4},
            {'worker_id': ids[2], 'present': False, 'absence_reason': 'отпуск'},
            {'worker_id': ids[3], 'present': True},
        ]}).raise_for_status()
        s.status('используемый сотрудник деактивирован', admin.delete(f'/api/refs/workers/{ids[3]}'), 409)
        current = pro.get('/api/daily-report', params={'on_date': day.isoformat()}).raise_for_status().json()
        path = f"/api/reports/{current['id']}"
        pro.post(path + '/rollcall', json={'worker_id': ids[0], 'present': False}).raise_for_status()
        r = pro.post(path + '/rollcall/copy-yesterday')
        if not s.status('перенос', r, 200):
            return
        report = r.json()
        rows = {x['worker_id']: x for x in report['rollcall']}
        s.eq('добавлен только новый активный вышедший', set(rows), {ids[0], ids[1]})
        s.eq('существующая неявка сохранена', rows[ids[0]]['present'], False)
        s.eq('часы новой смены по нормативу', rows[ids[1]]['hours'], report['shift_hours'])
        s.check('место наследуется от текущего отчёта', rows[ids[1]]['inherits_place'])
        s.eq('вчерашняя неявка и неактивный не добавлены', report['copy_yesterday'],
             {'added': 1, 'present': 3, 'inactive': 1})
        s.check('перекличка зафиксирована', bool(report['rollcall_at']))
        repeat = pro.post(path + '/rollcall/copy-yesterday').raise_for_status().json()
        s.eq('повтор не создаёт дубликаты', repeat['copy_yesterday']['added'], 0)
        s.eq('повтор не меняет строки', repeat['rollcall'], report['rollcall'])
        s.status('чужой прораб не может менять отчёт', other.post(path + '/rollcall/copy-yesterday'), 403)
        s.status('офис не может менять отчёт', office.post(path + '/rollcall/copy-yesterday'), 403)
        other.post('/api/reports/rollcall', json={'day': previous.isoformat(), 'shift': 'night',
                    'brigade': [{'worker_id': ids[4], 'present': True}]}).raise_for_status()
        night = pro.get('/api/daily-report', params={'on_date': day.isoformat(), 'shift': 'night'}).raise_for_status().json()
        empty = pro.post(f"/api/reports/{night['id']}/rollcall/copy-yesterday").raise_for_status().json()
        s.eq('чужая бригада и другая смена не используются', empty['copy_yesterday']['present'], 0)
        s.check('пустой перенос не подаёт перекличку', not empty['rollcall_at'])
        older = pro.get('/api/daily-report', params={'on_date': (day + timedelta(days=2)).isoformat()}).raise_for_status().json()
        no_previous = pro.post(f"/api/reports/{older['id']}/rollcall/copy-yesterday").raise_for_status().json()
        s.eq('более ранний отчёт не подменяет вчерашний', no_previous['copy_yesterday']['present'], 0)
        work_type = next(x for x in pro.get('/api/refs/work-types').raise_for_status().json()['items']
                         if not x.get('is_shop') and not x.get('is_rebar'))
        pro.post(path + '/work-items', json={'work_type_id': work_type['id'], 'volume': 1}).raise_for_status()
        pro.post(path + '/sign', json={}).raise_for_status()
        pro.post(path + '/submit').raise_for_status()
        s.status('отправленный отчёт защищён', pro.post(path + '/rollcall/copy-yesterday'), 409)


if __name__ == '__main__':
    raise SystemExit(run(Suite('s34', 'Бригада как вчера'), body))
