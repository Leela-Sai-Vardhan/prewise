create index if not exists messages_created_at_idx on messages (created_at);
create index if not exists activities_created_at_idx on activities (created_at);
create index if not exists audit_log_created_at_idx on audit_log (created_at desc);
create index if not exists webhook_events_created_at_idx on webhook_events (created_at);
create index if not exists error_queue_created_at_idx on error_queue (created_at desc);
create index if not exists leads_status_updated_at_idx on leads (status, updated_at desc);

create or replace function public.dashboard_snapshot(
  p_kind text,
  p_from timestamptz,
  p_to timestamptz
)
returns jsonb
language sql
stable
set search_path = public
as $$
  select case p_kind
    when 'metrics' then jsonb_build_object(
      'leads', coalesce((
        select jsonb_agg(to_jsonb(l) order by l.created_at, l.id)
        from leads l
        where l.created_at >= p_from and l.created_at <= p_to
      ), '[]'::jsonb),
      'messages', coalesce((
        select jsonb_agg(to_jsonb(m) order by m.created_at, m.id)
        from messages m
        where m.lead_id in (
          select id from leads where created_at >= p_from and created_at <= p_to
        )
      ), '[]'::jsonb),
      'activities', coalesce((
        select jsonb_agg(to_jsonb(a) order by a.created_at, a.id)
        from activities a
        where a.created_at >= p_from and a.created_at <= p_to
      ), '[]'::jsonb),
      'audit', coalesce((
        select jsonb_agg(to_jsonb(au) order by au.created_at, au.id)
        from audit_log au
        where au.created_at >= p_from and au.created_at <= p_to
      ), '[]'::jsonb),
      'review_leads', coalesce((
        select jsonb_agg(to_jsonb(r) order by r.updated_at desc, r.id)
        from (
          select * from leads
          where status = 'Handed Over'
          order by updated_at desc, id
          limit 5
        ) r
      ), '[]'::jsonb),
      'review_activities', coalesce((
        select jsonb_agg(to_jsonb(a) order by a.created_at, a.id)
        from activities a
        where a.lead_id in (
          select id from leads where status = 'Handed Over' order by updated_at desc, id limit 5
        )
      ), '[]'::jsonb),
      'review_messages', coalesce((
        select jsonb_agg(to_jsonb(x) order by x.lead_id)
        from (
          select distinct on (m.lead_id) m.lead_id, m.direction, m.body, m.created_at, m.id
          from messages m
          where m.direction = 'in'
            and m.lead_id in (
              select id from leads where status = 'Handed Over' order by updated_at desc, id limit 5
            )
          order by m.lead_id, m.created_at desc, m.id desc
        ) x
      ), '[]'::jsonb)
    )
    when 'automation' then jsonb_build_object(
      'leads_total', (
        select count(*) from leads where created_at >= p_from and created_at <= p_to
      ),
      'scored_count', (
        select count(*) from leads
        where created_at >= p_from and created_at <= p_to and score is not null
      ),
      'pending_review', (
        select count(*) from leads where status = 'Handed Over'
      ),
      'status_counts', coalesce((
        select jsonb_agg(jsonb_build_object('status', s.status, 'count', s.cnt) order by s.status)
        from (select status, count(*) as cnt from leads group by status) s
      ), '[]'::jsonb),
      'event_stats', (
        select jsonb_build_object(
          'total', count(*),
          'processed', count(*) filter (where state = 'processed'),
          'failed', count(*) filter (where state = 'failed')
        )
        from webhook_events
        where created_at >= p_from and created_at <= p_to
      ),
      'message_stats', (
        select jsonb_build_object(
          'inbound', count(*) filter (where direction = 'in'),
          'outbound', count(*) filter (where direction = 'out'),
          'failed', count(*) filter (where direction = 'out' and status = 'failed'),
          'simulated', count(*) filter (where direction = 'out' and status = 'simulated'),
          'by_status', coalesce((
            select jsonb_agg(jsonb_build_object('status', st.status, 'count', st.cnt) order by st.status)
            from (
              select status, count(*) as cnt from messages
              where created_at >= p_from and created_at <= p_to
              group by status
            ) st
          ), '[]'::jsonb)
        )
        from messages
        where created_at >= p_from and created_at <= p_to
      ),
      'activity_stats', (
        select jsonb_build_object(
          'routing', count(*) filter (where type in (
            'ask_clarifying_questions', 'start_booking', 'send_follow_up', 'send_nurture', 'park',
            'handover_sensitive', 'handover_low_confidence', 'handover_extraction_failed',
            'handover_message_limit', 'handover_clarification_timeout', 'identity_conflict', 'opted_out'
          )),
          'bookings', count(*) filter (where type in ('calcom_booked', 'calcom_rescheduled', 'calcom_cancelled')),
          'timeouts', count(*) filter (where type = 'clarification_timeout')
        )
        from activities
        where created_at >= p_from and created_at <= p_to
      ),
      'audit_stats', (
        select jsonb_build_object(
          'entries', count(*),
          'ai_calls', count(*) filter (where latency_ms is not null)
        )
        from audit_log
        where created_at >= p_from and created_at <= p_to
      ),
      'recent_audit', coalesce((
        select jsonb_agg(to_jsonb(x) order by x.created_at desc, x.id desc)
        from (
          select * from audit_log
          where created_at >= p_from and created_at <= p_to
          order by created_at desc, id desc
          limit 20
        ) x
      ), '[]'::jsonb),
      'error_stats', (
        select jsonb_build_object(
          'pending', (select count(*) from error_queue where state = 'pending'),
          'by_stage', coalesce((
            select jsonb_agg(jsonb_build_object('stage', es.stage, 'count', es.cnt) order by es.stage)
            from (
              select stage, count(*) as cnt from error_queue
              where created_at >= p_from and created_at <= p_to
              group by stage
            ) es
          ), '[]'::jsonb)
        )
      ),
      'error_queue', coalesce((
        select jsonb_agg(to_jsonb(x) order by x.created_at desc, x.id desc)
        from (
          select * from error_queue
          order by created_at desc, id desc
          limit 50
        ) x
      ), '[]'::jsonb)
    )
    else '{}'::jsonb
  end;
$$;

revoke all on function public.dashboard_snapshot(text, timestamptz, timestamptz) from public, anon, authenticated;
grant execute on function public.dashboard_snapshot(text, timestamptz, timestamptz) to service_role;
