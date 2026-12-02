"""Daily headcount uses submitted rollcalls for yesterday's night and today's day."""
from contextlib import closing
from _harness import Suite, run
from s27_work_location import walk


def body(s):
    day, previous = '2025-01-01', '2024-12-31'
    url = '/api/headcount/daily-dashboard'
    with closing(s.client('prorab')) as pro, closing(s.client('prorab2')) as other, \
         closing(s.client('shop_foreman')) as shop, closing(s.client('engineer')) as engineer, \
         closing(s.client('manager')) as manager, closing(s.client('admin')) as admin, \
         closing(s.client()) as anon:
        workers = pro.get('/api/workers/search', params={'q': 'ов', 'limit': 4}).raise_for_status().json()['items']
        ids = [w['id'] for w in workers]

        def submit(date, shift, brigade):
            return pro.post('/api/reports/rollcall', json={
                'day': date, 'shift': shift, 'brigade': brigade,
            }).raise_for_status().json()

        albums = walk(engineer.get('/api/object-tree', params={'with_stats': False}).raise_for_status().json()['tree'])
        album = next(a for a in albums if a['type'] == 'album' and a['code'] == 'КЖ-15.4')
        night = submit(previous, 'night', [
            {'worker_id': ids[0], 'present': True, 'album_id': album['id']},
            {'worker_id': ids[1], 'present': False, 'absence_reason': 'выходной', 'album_id': album['id']},
            {'worker_id': ids[2], 'present': False, 'absence_reason': ' Выходной '},
            {'worker_id': ids[3], 'present': False, 'absence_reason': 'болеет'},
        ])
        pro.post(f"/api/reports/{night['id']}/rollcall/confirm", json={
            'front': 'Армирование плиты',
        }).raise_for_status()
        daytime = submit(day, 'day', [{'worker_id': ids[0], 'present': True, 'album_id': album['id']},
                                      {'worker_id': ids[2], 'present': True}])
        submit(previous, 'day', [{'worker_id': ids[3], 'present': True}])
        submit(day, 'night', [{'worker_id': ids[3], 'present': True}])
        draft = other.get('/api/daily-report', params={'on_date': day, 'shift': 'day'}).raise_for_status().json()
        other.post(f"/api/reports/{draft['id']}/rollcall", json={
            'worker_id': ids[3], 'draft_only': True, 'album_id': album['id'],
        }).raise_for_status()
        empty = shop.get('/api/daily-report', params={'on_date': previous, 'shift': 'night'}).raise_for_status().json()
        shop.post(f"/api/reports/{empty['id']}/rollcall/confirm", json={'front': ''}).raise_for_status()

        data = engineer.get(url, params={'on_date': day}).raise_for_status().json()
        s.eq('ночь предыдущего года и день выбранной даты', (data['shifts']['night']['date'], data['shifts']['day']['date']), (previous, day))
        s.eq('сумма явок, включая сотрудника в обеих сменах', (data['shifts']['night']['people'], data['shifts']['day']['people'], data['total_people']), (1, 2, 3))
        s.eq('пустая поданная перекличка включена в число подач', (data['shifts']['night']['submitted'], data['shifts']['day']['submitted']), (2, 1))
        reports = {r['report_id']: r for r in data['reports']}
        s.eq('только выбранные смены', set(reports), {night['id'], daytime['id'], draft['id'], empty['id']})
        s.eq('обе смены связаны с одним прорабом', reports[night['id']]['foreman_id'], reports[daytime['id']]['foreman_id'])
        s.check('разные прорабы имеют разные идентификаторы', reports[night['id']]['foreman_id'] != reports[draft['id']]['foreman_id'])
        s.eq('черновик не считается нулевой подачей', (reports[draft['id']]['people'], reports[draft['id']]['rollcall_at']), (None, None))
        s.eq('поданная пустая бригада', reports[empty['id']]['people'], 0)
        night_row = reports[night['id']]
        s.eq('общая численность включает всех в перекличке', night_row['brigade_size'], 4)
        s.eq('отсутствующие сгруппированы без персональных данных', night_row['absence_reasons'],
             [{'reason': 'болеет', 'count': 1}, {'reason': 'выходной', 'count': 2}])
        s.eq('полный путь места явки и фронт работ', (night_row['places'], night_row['front']),
             ([{'path': next(x['work_place_path'] for x in night['rollcall'] if x['present']), 'count': 1}],
              'Армирование плиты'))
        s.eq('альбомы учитывают только явки, а не отсутствующих', night_row['albums'],
             [{'album_id': album['id'], 'code': album['code'], 'count': 1}])
        s.eq('альбом и явка без альбома в дневной смене',
             {x['album_id']: (x['code'], x['count']) for x in reports[daytime['id']]['albums']},
             {album['id']: (album['code'], 1), None: (None, 1)})
        s.eq('альбомы не поданной и пустой перекличек',
             (reports[draft['id']]['albums'], reports[empty['id']]['albums']), ([], []))
        s.eq('данные комплекса не раскрывают черновик', reports[draft['id']]['terminal_albums'], [])
        s.eq('альбом комплекса включён в отдельную сводку', night_row['terminal_albums'],
             [{'album_id': album['id'], 'code': album['code'], 'count': 1}])
        s.eq('детали черновика не раскрываются',
             [reports[draft['id']][key] for key in ('brigade_size', 'absence_reasons', 'places', 'front')],
             [None, [], [], None])
        s.eq('численность поданной пустой бригады', reports[empty['id']]['brigade_size'], 0)
        rc = next(x for x in daytime['rollcall'] if x['worker_id'] == ids[2])
        pro.patch(f"/api/reports/{daytime['id']}/rollcall/{rc['id']}", json={'present': False}).raise_for_status()
        s.eq('изменение после подачи учитывается сразу', engineer.get(url, params={'on_date': day}).raise_for_status().json()['total_people'], 2)
        edited = next(r for r in engineer.get(url, params={'on_date': day}).raise_for_status().json()['reports']
                      if r['report_id'] == daytime['id'])
        s.eq('явка меняется, состав сохраняется, причина без значения учтена',
             (edited['people'], edited['brigade_size'], edited['absence_reasons']),
             (1, 2, [{'reason': None, 'count': 1}]))
        s.eq('удалена явка без альбома после изменения', edited['albums'],
             [{'album_id': album['id'], 'code': album['code'], 'count': 1}])

        # Synthetic albums under other branches verify that classification uses
        # the nearest object, including a ВЗиС branch nested under the terminal.
        root = engineer.get('/api/object-tree', params={'with_stats': False}).raise_for_status().json()['tree'][0]
        vzis = engineer.post('/api/zones', json={'name': 'ВЗиС', 'parent_id': root['id']}).raise_for_status().json()
        vzis_child = engineer.post('/api/zones', json={'name': 'Участок ВЗиС', 'parent_id': vzis['id']}).raise_for_status().json()
        section = engineer.post('/api/work-places/sections', json={'name': 'Тест ВЗиС', 'zone_id': vzis_child['id']}).raise_for_status().json()
        vzis_album = engineer.post('/api/work-places/albums', json={'code': 'ТЕСТ-ВЗИС', 'section_id': section['id']}).raise_for_status().json()
        other_zone = engineer.post('/api/zones', json={'name': 'Другой объект'}).raise_for_status().json()
        other_section = engineer.post('/api/work-places/sections', json={'name': 'Тест другой объект', 'zone_id': other_zone['id']}).raise_for_status().json()
        other_album = engineer.post('/api/work-places/albums', json={'code': 'ТЕСТ-ДРУГОЙ', 'section_id': other_section['id']}).raise_for_status().json()
        mixed_day = '2025-02-10'
        mixed = submit(mixed_day, 'day', [
            {'worker_id': ids[0], 'present': True, 'album_id': album['id']},
            {'worker_id': ids[1], 'present': True, 'zone_id': vzis_child['id']},
            {'worker_id': ids[2], 'present': True, 'album_id': vzis_album['id']},
            {'worker_id': ids[3], 'present': True, 'album_id': other_album['id']},
        ])
        mixed_row = next(r for r in engineer.get(url, params={'on_date': mixed_day}).raise_for_status().json()['reports']
                         if r['report_id'] == mixed['id'])
        s.eq('сводка альбомов комплекса исключает ВЗиС, другие объекты и явки без альбома',
             mixed_row['terminal_albums'], [{'album_id': album['id'], 'code': album['code'], 'count': 1}])
        s.eq('общая численность и прежнее поле альбомов сохраняются',
             (mixed_row['people'], sum(item['count'] for item in mixed_row['albums'])), (4, 4))
        for client, status in [(pro, 403), (anon, 401), (manager, 200), (admin, 200)]:
            s.status('доступ по роли', client.get(url, params={'on_date': day}), status)
        s.status('некорректная дата отклонена', engineer.get(url, params={'on_date': 'bad'}), 422)
        s.status('минимальная дата отклонена', engineer.get(url, params={'on_date': '0001-01-01'}), 422)


if __name__ == '__main__':
    raise SystemExit(run(Suite('s38', 'Численность за сутки'), body))
