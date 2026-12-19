CREATE TABLE public.early_access_leads (
    lead_id UUID PRIMARY KEY,

    full_name TEXT NOT NULL
        CHECK (char_length(btrim(full_name)) BETWEEN 2 AND 100),

    email TEXT NOT NULL
        CHECK (char_length(email) BETWEEN 3 AND 254)
        CHECK (email = btrim(email)),

    company_name TEXT NOT NULL
        CHECK (char_length(btrim(company_name)) BETWEEN 1 AND 150),

    use_case TEXT NOT NULL
        CHECK (char_length(btrim(use_case)) BETWEEN 10 AND 2000),

    status TEXT NOT NULL DEFAULT 'new'
        CHECK (
            status IN (
                'new',
                'contacted',
                'qualified',
                'converted',
                'rejected'
            )
        ),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX early_access_leads_email_unique
    ON public.early_access_leads (lower(email));

CREATE INDEX early_access_leads_created_at_idx
    ON public.early_access_leads (created_at DESC);