(function () {
    'use strict';
    var DICT = {
        // ── menu ──
        'Main': 'Mkuu', 'Dashboard': 'Dashibodi', 'POS Terminal': 'Kituo cha Mauzo', 'Inventory': 'Bidhaa na Stoo',
        'Products': 'Bidhaa', 'Inventory Levels': 'Viwango vya Stoo', 'Categories': 'Kategoria', 'Departments': 'Idara',
        'Sales': 'Mauzo', 'Sales History': 'Historia ya Mauzo', 'Customers': 'Wateja', 'Expenses': 'Matumizi',
        'Mobile Money': 'Pesa za Simu', 'Reports': 'Ripoti', 'Reports & P&L': 'Ripoti na Faida/Hasara',
        'Management': 'Usimamizi', 'Staff': 'Wafanyakazi', 'Performance': 'Utendaji', 'logs': 'Mahudhurio',
        'Branches': 'Matawi', 'Branch Overview': 'Muhtasari wa Matawi', 'Users': 'Watumiaji',
        'My Account': 'Akaunti Yangu', 'Platform': 'Jukwaa', 'All Accounts': 'Akaunti Zote', 'Sign Out': 'Toka',
        'Switch to phone layout': 'Tumia mpangilio wa simu', 'Switch to PC layout': 'Tumia mpangilio wa kompyuta',
        'Light theme': 'Mandhari meupe', 'Dark theme': 'Mandhari meusi', 'Back to Platform': 'Rudi Jukwaani',
        'users active': 'watumiaji wanatumia', 'user active': 'mtumiaji anatumia',
        // ── dashboard ──
        'Dashboard overview': 'Muhtasari wa dashibodi', 'Welcome back,': 'Karibu tena,', 'New Sale': 'Mauzo Mapya',
        "Today's Revenue": 'Mapato ya Leo', 'Gross Profit Today': 'Faida ya Jumla Leo',
        'Expenses Today': 'Matumizi ya Leo', 'Net Profit Today': 'Faida Halisi Leo', 'Transactions': 'Miamala',
        'Debtors': 'Wadaiwa', 'Follow up': 'Fuatilia', 'Mobile Money Today': 'Pesa za Simu Leo',
        'Full report →': 'Ripoti kamili →', 'Revenue': 'Mapato', 'Cost of goods': 'Gharama ya bidhaa',
        'Gross profit': 'Faida ya jumla', 'Net profit': 'Faida halisi', 'View stock': 'Tazama stoo',
        'Out of stock': 'Zimeisha', 'Uncategorised': 'Bila kategoria', 'Sales this week': 'Mauzo ya wiki hii',
        'Overview': 'Muhtasari', 'Recent sales': 'Mauzo ya hivi karibuni', 'View all': 'Tazama zote',
        'No sales yet —': 'Hakuna mauzo bado —', 'make your first sale': 'fanya mauzo yako ya kwanza',
        // ── common ──
        'Receipt': 'Risiti', 'Cashier': 'Mhudumu', 'Branch': 'Tawi', 'Amount': 'Kiasi', 'Payment': 'Malipo',
        'Time': 'Muda', 'Add': 'Ongeza', 'Save': 'Hifadhi', 'Cancel': 'Ghairi', 'Delete': 'Futa', 'Edit': 'Hariri',
        'Search': 'Tafuta', 'Filter': 'Chuja', 'Clear': 'Safisha', 'Reset': 'Weka upya', 'Close': 'Funga',
        'Name': 'Jina', 'Phone': 'Simu', 'Email': 'Barua pepe', 'Address': 'Anwani', 'Date': 'Tarehe',
        'Description': 'Maelezo', 'Category': 'Kategoria', 'Department': 'Idara', 'Product': 'Bidhaa',
        'Quantity': 'Idadi', 'Qty': 'Idadi', 'Total': 'Jumla', 'Status': 'Hali', 'Actions': 'Vitendo',
        'Action': 'Kitendo', 'Role': 'Nafasi', 'Created': 'Imeundwa', 'Today': 'Leo', 'Month': 'Mwezi',
        'Manage': 'Simamia', 'Details': 'Maelezo', 'View': 'Tazama', 'Back': 'Rudi', 'Profit': 'Faida', 'Loss': 'Hasara',
        // ── reports & expenses ──
        'Reports & Analytics': 'Ripoti na Uchambuzi',
        'Profit and loss, expenses and best sellers': 'Faida na hasara, matumizi na bidhaa zinazouzwa zaidi',
        'Export PDF': 'Pakua PDF', 'This week': 'Wiki hii', 'This month': 'Mwezi huu', 'This year': 'Mwaka huu',
        'Profit & loss': 'Faida na hasara', 'Advice': 'Ushauri', 'Sales trend': 'Mwenendo wa mauzo',
        'Expenses by category': 'Matumizi kwa kategoria', 'Top products': 'Bidhaa zinazoongoza',
        'Top categories': 'Kategoria zinazoongoza', 'Expenses breakdown': 'Mchanganuo wa matumizi',
        '% of revenue': '% ya mapato', 'Minimize': 'Punguza', 'Monitor': 'Fuatilia', 'Keep the same': 'Endelea hivyo',
        'No sales in this period': 'Hakuna mauzo katika kipindi hiki', 'No expenses recorded': 'Hakuna matumizi yaliyorekodiwa',
        'Track and manage business expenses': 'Fuatilia na simamia matumizi ya biashara',
        'Record expense': 'Rekodi matumizi', 'Total expenses': 'Jumla ya matumizi',
        'Expense records': 'Rekodi za matumizi', 'Recorded by': 'Imerekodiwa na', 'Rent': 'Kodi',
        'Salaries': 'Mishahara', 'Utilities (water, electricity)': 'Huduma (maji, umeme)', 'Transport': 'Usafiri',
        'Marketing': 'Masoko', 'Maintenance & repairs': 'Matengenezo', 'Office supplies': 'Vifaa vya ofisi',
        'Stock purchase': 'Ununuzi wa stoo', 'Other': 'Nyingine', 'What was it for?': 'Ilikuwa ya nini?',
        'Amount (TZS)': 'Kiasi (TZS)',
        // ── stock & products ──
        'Monitor and manage your inventory': 'Fuatilia na simamia bidhaa zako', 'Manage products': 'Simamia bidhaa',
        'Total products': 'Jumla ya bidhaa', 'Low stock items': 'Bidhaa zinazoisha', 'Needs restock': 'Zinahitaji kuongezwa',
        'Stock value (at cost)': 'Thamani ya stoo (kwa gharama)', 'In stock': 'Zilizopo', 'Minimum': 'Kiwango cha chini',
        'Restock': 'Ongeza stoo', 'Adjust': 'Rekebisha', 'Transfer stock': 'Hamisha stoo', 'Transfer': 'Hamisha',
        'From branch': 'Kutoka tawi', 'To branch': 'Kwenda tawi', 'Units sold': 'Vilivyouzwa',
        'Top selling products': 'Bidhaa zinazouzwa zaidi', 'All stock': 'Stoo yote', 'Buy price': 'Bei ya kununua',
        'Sell price': 'Bei ya kuuza', 'Margin': 'Kiwango cha faida', 'Update stock': 'Sasisha stoo',
        'Adjust stock': 'Rekebisha stoo', 'Add stock (restock)': 'Ongeza stoo', 'Remove stock': 'Punguza stoo',
        'Add product': 'Ongeza bidhaa', 'Barcode': 'Msimbo pau', 'Unit': 'Kipimo', 'Min': 'Chini',
        // ── staff, Logs, users ──
        'Staff Management': 'Usimamizi wa Wafanyakazi', 'Employees, Logs and salaries': 'Wafanyakazi, mahudhurio na mishahara',
        'Total Staff': 'Jumla ya Wafanyakazi', 'Signed In Today': 'Walioingia Leo',
        'Monthly Salary Bill': 'Mshahara wa Mwezi', 'Staff Recommendation': 'Pendekezo la Wafanyakazi',
        'Staff List': 'Orodha ya Wafanyakazi', 'Account': 'Akaunti', 'Right Now': 'Sasa hivi',
        'Days Present': 'Siku za Kuhudhuria', 'Salary (this month)': 'Mshahara (mwezi huu)',
        'Set Salary': 'Weka Mshahara', 'Pay': 'Lipa', 'Paid': 'Imelipwa', 'Not set': 'Haijawekwa',
        'Online': 'Mtandaoni', 'Offline': 'Nje ya mtandao', 'Enabled': 'Imewashwa', 'Disabled': 'Imezimwa',
        'Active Now': 'Wanaotumia Sasa', 'Check In': 'Kuingia', 'Check Out': 'Kutoka', 'Hours': 'Saa',
        'Active': 'Hai', 'Logged out': 'Ametoka', 'Timed out': 'Muda umeisha', 'Signed In': 'Aliingia',
        'Last Activity': 'Shughuli ya Mwisho', 'Hours Worked Today': 'Saa Zilizofanya Kazi Leo',
        'Nobody is signed in': 'Hakuna aliyeingia', 'Staff Performance': 'Utendaji wa Wafanyakazi',
        'User Management': 'Usimamizi wa Watumiaji', 'Add user': 'Ongeza mtumiaji', 'Total Users': 'Jumla ya Watumiaji',
        'Inactive': 'Hawatumii', 'Admins': 'Wasimamizi', 'Disabled Accounts': 'Akaunti Zilizozimwa',
        'Full Name': 'Jina Kamili', 'Username': 'Jina la mtumiaji', 'Password': 'Nenosiri', 'Cashier (limited access)': 'Mhudumu (ufikiaji mdogo)',
        'Manager (branch access)': 'Meneja (ufikiaji wa tawi)', 'Save Changes': 'Hifadhi Mabadiliko',
        // ── POS & customers ──
        'Cart': 'Kikapu', 'Clear All': 'Futa Vyote', 'All': 'Zote', 'Cart is empty': 'Kikapu kitupu',
        'Click products to add': 'Bofya bidhaa kuongeza', 'Items': 'Vitu', 'TOTAL': 'JUMLA', 'Cash': 'Pesa taslimu',
        'Card': 'Kadi', 'Credit': 'Mkopo', 'Change': 'Chenji', 'Complete Sale': 'Kamilisha Mauzo',
        'Print': 'Chapisha', 'Thank you for shopping!': 'Asante kwa kununua!', 'Come again': 'Karibu tena',
        'Search product or scan barcode...': 'Tafuta bidhaa au changanua msimbo pau...',
        'Amount paid by customer': 'Kiasi alicholipa mteja', 'Notes (optional)': 'Maelezo (hiari)',
        '— Walk-in Customer —': '— Mteja wa kawaida —', 'Add customer': 'Ongeza mteja',
        'Record Payment': 'Rekodi Malipo', 'Balance Owed': 'Deni', 'Credit limit': 'Kikomo cha mkopo',
        // ── branches, platform, account ──
        'Branch Management': 'Usimamizi wa Matawi', 'Add branch': 'Ongeza tawi', 'Location': 'Mahali',
        'Business profile': 'Wasifu wa biashara', 'Business phone': 'Simu ya biashara', 'Save profile': 'Hifadhi wasifu',
        'Current password': 'Nenosiri la sasa', 'New password': 'Nenosiri jipya', 'Account': 'Akaunti',
        'Accounts created': 'Akaunti zilizofunguliwa', 'Awaiting email': 'Zinasubiri barua pepe', 'Suspended': 'Imesimamishwa',
        'Using it now': 'Wanaotumia sasa', 'Open': 'Fungua', 'Suspend': 'Simamisha', 'Activate': 'Washa',
        'Owner': 'Mmiliki', 'Last active': 'Mwisho kutumia',
        // ── sign-in pages ──
        'Sign in': 'Ingia', 'Welcome back. Enter your details to continue.': 'Karibu tena. Weka taarifa zako ili kuendelea.',
        'Username or email': 'Jina la mtumiaji au barua pepe', 'Forgot password?': 'Umesahau nenosiri?',
        'Create an account': 'Fungua akaunti', 'Create your business account': 'Fungua akaunti ya biashara yako',
        'We will email you a code to verify your address.': 'Tutakutumia msimbo kwa barua pepe ili kuthibitisha anwani yako.',
        'Business name': 'Jina la biashara', 'Your full name': 'Jina lako kamili', 'Phone number': 'Namba ya simu',
        'Confirm password': 'Thibitisha nenosiri', 'At least 8 characters, with a letter and a number.': 'Angalau herufi 8, zikiwa na herufi na namba.',
        'Already registered?': 'Tayari umesajiliwa?', 'Check your email': 'Angalia barua pepe yako',
        'Verification code': 'Msimbo wa uthibitisho', 'Verify email': 'Thibitisha barua pepe',
        'Send a new code': 'Tuma msimbo mpya', 'Use a different email': 'Tumia barua pepe nyingine',
        'Back to sign in': 'Rudi kuingia', 'Forgot your password?': 'Umesahau nenosiri lako?',
        'Send code': 'Tuma msimbo', 'Enter the code': 'Weka msimbo', 'Confirm new password': 'Thibitisha nenosiri jipya',
        'Change password': 'Badilisha nenosiri', 'Code': 'Msimbo',
        'Invalid username or password.': 'Jina la mtumiaji au nenosiri si sahihi.',
        'Email verified! You can sign in now.': 'Barua pepe imethibitishwa! Sasa unaweza kuingia.',
        'That code is not correct.': 'Msimbo huo si sahihi.',
        'That code has expired. Please request a new one.': 'Msimbo huo umeisha muda. Tafadhali omba mpya.',
        'Password changed. Please sign in with your new password.': 'Nenosiri limebadilishwa. Tafadhali ingia kwa nenosiri jipya.',
        'If that email has an account, we sent a 6-digit code to it.': 'Kama barua pepe hiyo ina akaunti, tumetuma msimbo wa tarakimu 6.',
        'The two passwords do not match.': 'Nenosiri mbili hazilingani.',
        'Enter a valid email address.': 'Weka barua pepe halali.',
        'Too many attempts. Please wait 15 minutes and try again.': 'Majaribio mengi mno. Tafadhali subiri dakika 15 ujaribu tena.',
        'Void sale': 'Batilisha mauzo', 'Reason': 'Sababu', 'Voided': 'Yamebatilishwa', 'Completed': 'Yamekamilika',
        'This sale was voided.': 'Mauzo haya yamebatilishwa.',
        'Why is this sale being voided?': 'Kwa nini mauzo haya yanabatilishwa?',
        'Void this sale and return the items to stock?': 'Batilisha mauzo haya na urudishe bidhaa stooni?',
        '30 minutes without activity counts as signed out.': 'Dakika 30 bila shughuli inahesabiwa kama umetoka.',
        'You were signed out after 30 minutes of inactivity. Please sign in again.': 'Umetolewa baada ya dakika 30 bila shughuli. Tafadhali ingia tena.',
        'Sale voided. Stock has been returned.': 'Mauzo yamebatilishwa. Stoo imerudishwa.',
        'Enter a short reason for voiding this sale.': 'Weka sababu fupi ya kubatilisha mauzo haya.',
        'You cannot void this sale.': 'Huwezi kubatilisha mauzo haya.',
        'This sale is already voided.': 'Mauzo haya yameshabatilishwa.',
        'Inventory Levels': 'Viwango vya Bidhaa', 'Inventory history': 'Historia ya bidhaa', 'Logs': 'Kumbukumbu',
        'Log Records': 'Rekodi za Kumbukumbu', 'Requests': 'Maombi', 'Access requests': 'Maombi ya kujiunga',
        'Approve': 'Kubali', 'Reject': 'Kataa', 'Waiting for approval': 'Yanasubiri idhini',
        'Your business code': 'Msimbo wa biashara yako', 'New code': 'Msimbo mpya',
        'Open a new business': 'Fungua biashara mpya', 'Join a business': 'Jiunge na biashara',
        'Business code': 'Msimbo wa biashara', 'Earlier decisions': 'Maamuzi ya awali',
        'Groups': 'Vikundi', 'Groups and tasks': 'Vikundi na kazi', 'My Tasks': 'Kazi Zangu', 'My tasks': 'Kazi zangu',
        'Roles': 'Majukumu', 'Permissions': 'Ruhusa', 'New group': 'Kikundi kipya', 'New task': 'Kazi mpya',
        'Assign task': 'Wape kazi', 'Mark done': 'Imekamilika', 'Undo': 'Tendua', 'To do': 'Za kufanya', 'Done': 'Zimekamilika',
        'Overdue': 'Imechelewa', 'Members': 'Wanachama', 'Create group': 'Unda kikundi', 'Save permissions': 'Hifadhi ruhusa',
        'Reset to standard': 'Rudisha kawaida', 'Only the owner can': 'Mmiliki pekee anaweza',
        'Analytics': 'Uchambuzi', 'Daily': 'Kila siku', 'Weekly': 'Kila wiki', 'Monthly': 'Kila mwezi', 'Yearly': 'Kila mwaka',
        'Show': 'Onyesha', 'From': 'Kuanzia', 'To': 'Hadi', 'Added': 'Imeongezwa', 'Last sold': 'Ilipouzwa mwisho',
        'Added from': 'Imeongezwa kuanzia', 'Added to': 'Imeongezwa hadi', 'Sold from': 'Imeuzwa kuanzia', 'Sold to': 'Imeuzwa hadi',
        'Sales and profit trend': 'Mwenendo wa mauzo na faida', 'Profit and loss': 'Faida na hasara',
        'Product trend': 'Mwenendo wa bidhaa', 'Cost of goods': 'Gharama ya bidhaa', 'Sales made': 'Mauzo yaliyofanyika'
    };
    var RULES = [
        [/^(\d+) records?$/, 'rekodi $1'], [/^(\d+) transactions?$/, 'miamala $1'],
        [/^(\d+) products?$/, 'bidhaa $1'], [/^(\d+) days?$/, 'siku $1'], [/^(\d+) accounts?$/, 'akaunti $1'],
        [/^([\d.]+)% of revenue$/, '$1% ya mapato'], [/^([\d.]+)% of total$/, '$1% ya jumla'],
        [/^([▲▼]) (\d+)% vs yesterday$/, '$1 $2% kuliko jana'],
        [/^Today's Profit & Loss — (.+)$/, 'Faida na Hasara ya Leo — $1'],
        [/^Log Records — (.+)$/, 'Rekodi za Mahudhurio — $1'],
        [/^Low stock — (\d+) products? need restocking$/, 'Stoo ndogo — bidhaa $1 zinahitaji kuongezwa'],
        [/^(\d+) left · min (\d+)$/, '$1 zimebaki · kiwango cha chini $2'],
        [/^Gross margin ([\d.]+)%$/, 'Margin ya jumla $1%']
    ];
    var lang = 'en', theme = 'dark';
    try { lang = localStorage.getItem('lang') || 'en'; theme = localStorage.getItem('theme') || 'dark'; } catch (e) {}

    function trText(en) {
        var k = en.trim();
        if (!k) return en;
        var sw = DICT[k];
        if (!sw) {
            for (var i = 0; i < RULES.length; i++) {
                if (RULES[i][0].test(k)) { sw = k.replace(RULES[i][0], RULES[i][1]); break; }
            }
        }
        return sw ? en.replace(k, function () { return sw; }) : en;
    }
    var SKIP = { SCRIPT: 1, STYLE: 1, TEXTAREA: 1, CODE: 1, PRE: 1, NOSCRIPT: 1 };
    function setNode(t) {
        if (t.__en === undefined) t.__en = t.nodeValue;
        t.nodeValue = lang === 'sw' ? trText(t.__en) : t.__en;
    }
    function applyText(root) {
        if (root.nodeType === 3) { if (root.parentNode && !SKIP[root.parentNode.nodeName]) setNode(root); return; }
        var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
            acceptNode: function (n) {
                var p = n.parentNode;
                return (p && !SKIP[p.nodeName] && n.nodeValue.trim()) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
            }
        });
        var nodes = [], n;
        while ((n = w.nextNode())) nodes.push(n);
        nodes.forEach(setNode);
    }
    var ATTRS = { 'placeholder': 'enPh', 'title': 'enTi', 'aria-label': 'enAl' };
    function applyAttrs(root) {
        if (!root.querySelectorAll) return;
        root.querySelectorAll('[placeholder],[title],[aria-label]').forEach(function (el) {
            Object.keys(ATTRS).forEach(function (a) {
                if (!el.hasAttribute(a)) return;
                var key = ATTRS[a];
                if (el.dataset[key] === undefined) el.dataset[key] = el.getAttribute(a);
                el.setAttribute(a, lang === 'sw' ? trText(el.dataset[key]) : el.dataset[key]);
            });
        });
    }
    function applyTitle() {
        if (document.__enTitle === undefined) document.__enTitle = document.title;
        document.title = lang === 'sw'
            ? document.__enTitle.split(' — ').map(trText).join(' — ') : document.__enTitle;
    }
    var observer;
    function watch() {
        if (observer) return;
        observer = new MutationObserver(function (muts) {
            if (lang !== 'sw') return;
            muts.forEach(function (m) {
                m.addedNodes.forEach(function (n) { applyText(n); applyAttrs(n); });
            });
        });
        observer.observe(document.body, { childList: true, subtree: true });
    }
    function applyAll() {
        applyText(document.body); applyAttrs(document.body); applyTitle();
        document.documentElement.lang = lang;
        if (lang === 'sw') watch();
    }
    function buildTools() {
        document.querySelectorAll('#prefsTools, #authTools').forEach(function (slot) {
            slot.innerHTML = '';
            var tb = document.createElement('button');
            tb.type = 'button'; tb.className = 'pref-btn';
            tb.textContent = theme === 'dark' ? 'Light theme' : 'Dark theme';
            tb.onclick = function () {
                try { localStorage.setItem('theme', theme === 'dark' ? 'light' : 'dark'); } catch (e) {}
                location.reload();
            };
            var lb = document.createElement('button');
            lb.type = 'button'; lb.className = 'pref-btn';
            lb.textContent = lang === 'sw' ? 'English' : 'Kiswahili';
            lb.onclick = function () {
                lang = lang === 'sw' ? 'en' : 'sw';
                try { localStorage.setItem('lang', lang); } catch (e) {}
                buildTools(); applyAll();
            };
            slot.appendChild(tb); slot.appendChild(lb);
        });
    }
    buildTools();
    if (lang === 'sw') applyAll();
})();