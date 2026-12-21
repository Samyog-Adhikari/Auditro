-- Optional development seed data (no real client PII)
INSERT INTO public.clients (code, legal_name, pan, vat_registered, pan_required_on_invoice, invoice_series, risk_level)
VALUES
    ('DEMO1', 'Demo Trading Pvt Ltd', '123456789', TRUE, TRUE, 'DEMO1-2083-\\d{4}', 'low'),
    ('DEMO2', 'Himalayan Services Pvt Ltd', '987654321', FALSE, TRUE, 'DEMO2-2083-\\d{4}', 'medium')
ON CONFLICT (code) DO NOTHING;

INSERT INTO public.master_tasks (title, description, client_id, gate, priority, recurrence, est_minutes)
SELECT
    'Daily Sales Bill Quality Check',
    'Verify all sales invoices issued today against #bill rules before senior review.',
    id, 'bill', 'high', 'daily', 30
FROM public.clients WHERE code = 'DEMO1'
ON CONFLICT DO NOTHING;
