-- =====================================================================================================================
-- 0004  Private storage buckets
--
-- Object path convention:  <owner_id>/<dataset_id>/<file>.   Buckets are PRIVATE; the browser never gets direct URLs.
-- The backend reads and writes with the service role after its own authorization check; the policies below also make
-- direct access through Supabase Storage safe, as a second layer.
-- =====================================================================================================================
insert into storage.buckets (id, name, public) values ('datasets', 'datasets', false), ('analysis', 'analysis', false), ('reports', 'reports', false)
  on conflict (id) do update set public = false;

create policy storage_dataset_read on storage.objects for select to authenticated
  using (bucket_id in ('datasets', 'analysis', 'reports') and public.dataset_role((storage.foldername(name))[2]) is not null);
create policy storage_dataset_insert on storage.objects for insert to authenticated
  with check (bucket_id in ('datasets', 'analysis', 'reports') and (storage.foldername(name))[1] = auth.uid()::text
              and public.dataset_role((storage.foldername(name))[2]) = 'owner' and public.current_user_active());
create policy storage_dataset_delete on storage.objects for delete to authenticated
  using (bucket_id in ('datasets', 'analysis', 'reports') and public.dataset_role((storage.foldername(name))[2]) = 'owner');
-- no update policy: objects are replaced by the backend, never edited by a client
