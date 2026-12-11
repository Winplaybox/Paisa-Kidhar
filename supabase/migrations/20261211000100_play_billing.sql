-- Google Play Billing for Premium on Android (Dodo stays for web).
alter table paisa.orders drop constraint if exists orders_provider_check;
alter table paisa.orders add constraint orders_provider_check check (provider in ('dodo','google_play'));
