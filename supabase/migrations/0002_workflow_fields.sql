alter table leads
  add column if not exists questions_asked integer not null default 0 check (questions_asked between 0 and 2),
  add column if not exists last_outbound_at timestamptz,
  add column if not exists signals jsonb not null default '[]'::jsonb;

alter table leads
  add constraint leads_message_count_max4 check (message_count <= 4);
