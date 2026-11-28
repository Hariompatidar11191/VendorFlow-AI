-- VendorFlow AI persistent database schema
-- Run this in Supabase SQL Editor for the project before deploying this branch.

create extension if not exists pgcrypto;

create table if not exists public.vendors (
    vendor_id text primary key,
    company_name text not null,
    contact_name text,
    email text,
    pan text,
    gstin text,
    bank_account text,
    ifsc text,
    country text,
    created_at timestamptz not null
);

create table if not exists public.processing_runs (
    run_id text primary key,
    vendor_id text not null references public.vendors(vendor_id) on delete cascade,
    status text not null default 'Submitted',
    started_at timestamptz not null,
    completed_at timestamptz,
    llm_provider text,
    decision_reason text
);

create table if not exists public.documents (
    document_id text primary key,
    run_id text not null references public.processing_runs(run_id) on delete cascade,
    original_filename text not null,
    stored_path text not null,
    file_type text not null,
    uploaded_at timestamptz not null
);

create table if not exists public.validation_results (
    validation_id text primary key,
    run_id text not null references public.processing_runs(run_id) on delete cascade,
    check_name text not null,
    result text not null,
    details text,
    created_at timestamptz not null
);

create table if not exists public.execution_events (
    event_id text primary key,
    run_id text not null references public.processing_runs(run_id) on delete cascade,
    stage text not null,
    status text not null,
    details text,
    created_at timestamptz not null
);

create table if not exists public.run_results (
    run_id text primary key references public.processing_runs(run_id) on delete cascade,
    result jsonb not null,
    updated_at timestamptz not null
);

create index if not exists idx_processing_runs_started_at
    on public.processing_runs(started_at desc);
create index if not exists idx_processing_runs_vendor_id
    on public.processing_runs(vendor_id);
create index if not exists idx_documents_run_id
    on public.documents(run_id);
create index if not exists idx_execution_events_run_id
    on public.execution_events(run_id);
create index if not exists idx_validation_results_run_id
    on public.validation_results(run_id);

-- Private bucket. Service-role credentials used only by the server-side app
-- can upload/download files; do not expose the service-role key in a browser.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('vendor-documents', 'vendor-documents', false, 209715200,
        array['application/pdf', 'image/png', 'image/jpeg'])
on conflict (id) do update
set public = false, file_size_limit = 209715200;
