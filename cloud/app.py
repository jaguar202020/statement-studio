"""Streamlit Community Cloud interface for Statement Studio."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import streamlit as st
from bank_profiles import BANK_PROFILES
from converter import extract_pdf, csv_bytes, NORMAL_FIELDS, RAW_FIELDS
from demo import example_pdf
from streamlit_review import editor_rows, save_edits, sort_by_date, export_ready, totals, balance_checks, apply_ledger
from webapp import _CONVERSIONS, MAX_BYTES

st.set_page_config(page_title='Statement Studio | PDF to Tally',page_icon='📄',layout='wide')
st.markdown('''<style>
.stApp { color:#192c50; }
.block-container { max-width:1600px; padding-top:2rem; }
[data-testid="stMarkdownContainer"] p, label, input, button, textarea { font-size:1rem !important; }
h1 { font-size:2.7rem !important; letter-spacing:-.04em; }
h2 { font-size:1.65rem !important; }
[data-testid="stMetric"] { border:1px solid #dce3ef; border-radius:16px; padding:20px; background:white; }
[data-testid="stMetricValue"] { font-size:1.8rem !important; }
[data-testid="stMetricValue"] p { font-size:1.6rem !important; }
[data-testid="stSidebar"] { border-right:1px solid #dce3ef; background:#edf1f9; }
[data-testid="stAlert"] p { line-height:1.6; }
.workspace-hero { background:#203e79; color:white; padding:30px 34px; border-radius:22px; margin:12px 0 24px; }
.workspace-hero h1 { color:white; margin:0; font-size:2.5rem !important; }
.workspace-hero p { color:#e3ebff; max-width:850px; line-height:1.6; margin-bottom:0; }
.eyebrow { font-size:.85rem; font-weight:700; letter-spacing:.13em; color:#cbdcff; }
.steps { display:flex; gap:12px; margin:20px 0; flex-wrap:wrap; }
.step { padding:12px 20px; background:#fff; border:1px solid #dce3ef; border-radius:12px; flex:1; min-width:160px; }
.step.active { background:#e8efff; border-color:#537bd0; color:#203e79; font-weight:700; }
@media(max-width:700px) { .workspace-hero { padding:22px; } .workspace-hero h1 { font-size:2rem !important; } }
</style>''',unsafe_allow_html=True)

state = st.session_state
if state.pop('reset_bank',False):
    state['bank'] = 'auto'
if state.pop('clear_upload',False):
    state.pop('pdf_password',None)
    state.pop('pdf_upload',None)
if state.pop('clear_review',False):
    state.pop('ocr_reviewed',None)
state.setdefault('revision',0)


def set_result(result, demonstration=False):
    state['result'] = result
    state['demonstration'] = demonstration
    if demonstration:state['reset_bank'] = True
    state['revision'] += 1
    state['clear_upload'] = True
    state['clear_review'] = True
    state.pop('page',None)
    state.pop('search',None)
    state.pop('type_filter',None)
    state.pop('review_filter',None)
    state.pop('jump_entry',None)


def new_statement():
    state.pop('result',None)
    state.pop('demonstration',None)
    state['clear_upload'] = True
    state['clear_review'] = True
    state['revision'] += 1
    st.rerun()


def run_extraction(data, password='', selected='auto', scanned=False, demonstration=False, ocr_layout='auto'):
    if not _CONVERSIONS.acquire(blocking=False):
        st.warning('Another statement is being processed. Please try again shortly.')
        return
    try:
        with st.spinner('Reading scanned pages with OCR…' if scanned else 'Extracting transactions and checking balances…'):
            result = extract_pdf(data,password=password,bank=selected,
                                 ocr_bank=(selected if ocr_layout=='selected' else 'auto') if scanned else None)
        set_result(result,demonstration)
    except ValueError as exc:
        st.error(str(exc))
    except Exception:
        st.error('Extraction failed. Check the file, password, selected bank and extraction mode.')
    finally:
        _CONVERSIONS.release()


with st.sidebar:
    st.header('Statement Studio')
    st.caption('YOUR ACCOUNTING WORKSPACE')
    st.markdown('### Bank statements')
    st.write('Convert · Review · Map · Export')
    st.caption('Public access · No sign-in required')
    st.caption('Version 1.3.0')
    st.divider()
    st.subheader('Your statements, your control')
    st.write('PDFs are sent to this app’s server for conversion. The application does not save uploaded PDFs or conversion results to a database or file library.')
    st.caption('Current results stay in your browser session. Choose New statement to clear them. Hosting-provider infrastructure is outside the app’s retention controls.')
    st.divider()
    with st.expander('Tally import guide'):
        st.write('Use exact ledger names from your Tally company. Back up the company, ensure both ledgers exist, and import the XML as vouchers. Review the result. Importing a statement twice can create duplicates.')
        st.caption('Live import into Tally has not been tested here.')
    if state.get('result') and st.button('New statement',width='stretch'):
        new_statement()

st.markdown('''<div class="workspace-hero"><div class="eyebrow">BANK STATEMENT WORKSPACE</div>
<h1>Your statements. Ready for the books.</h1>
<p>Turn bank PDFs into clear transactions. Check balances, map your Tally ledgers and export with confidence.</p></div>''',unsafe_allow_html=True)
stage = bool(state.get('result'))
st.markdown(f'''<div class="steps"><div class="step {'active' if not stage else ''}">01 &nbsp; Upload statement</div>
<div class="step {'active' if stage else ''}">02 &nbsp; Review & map ledgers</div>
<div class="step">03 &nbsp; Export to Tally</div></div>''',unsafe_allow_html=True)

names = {'auto':'Auto-detect bank',**{key:value['name'] for key,value in BANK_PROFILES.items()},'general':'General (Experimental)'}
with st.container(border=True):
    st.subheader('Choose your bank')
    selected = st.selectbox('Bank',list(names),format_func=names.get,key='bank',disabled=bool(state.get('result')))
    if selected == 'general':
        st.warning('Experimental automatic layout detection for other banks, including scanned PDFs. Check every entry, row count and total.')
    elif selected == 'auto':
        st.caption('Automatically detects digital layouts and scanned transaction columns. Scans require OCR review.')
    else:
        capability = 'Text extraction and OCR review' if BANK_PROFILES[selected]['text'] else 'OCR review profile; other text layouts are not verified'
        st.caption(f'{capability}. Support is for the supplied layouts; other templates may need an adapter.')
    with st.expander('Supported banks and layouts'):
        st.write('**Verified text layouts:** '+', '.join(p['name'] for p in BANK_PROFILES.values() if p['text']))
        st.write('**Automatic OCR (experimental):** detects columns without a bank template. Existing OCR profiles for all 12 listed banks remain available as fallbacks. Check and correct OCR fields against the PDF before export.')
    with st.expander('Automatic layout detection'):
        st.write('For digital PDFs, Auto-detect and General recognize header variations, stacked headings and reordered columns. Some unfamiliar table headers can be inferred when only one interpretation matches at least three transactions and their running balances.')
        st.caption('Automatic OCR detects headers and row positions from page images without a bank template. It is experimental and requires review. Select a named bank to access its existing OCR profile as a fallback.')

if not state.get('result'):
    with st.container(border=True):
        st.subheader('1. Upload your statement')
        options = ['Text-based PDF','Scanned PDF (OCR)']
        default_mode = 1 if selected in BANK_PROFILES and not BANK_PROFILES[selected]['text'] else 0
        mode = st.radio('Extraction mode',options,index=default_mode,horizontal=True,key=f'mode_{selected}')
        ocr_layout = 'auto'
        if mode == 'Scanned PDF (OCR)':
            strategies = ['auto','selected'] if selected in BANK_PROFILES else ['auto']
            if state.get('ocr_layout') not in strategies:state['ocr_layout']='auto'
            ocr_layout = st.selectbox('OCR layout',strategies,
                format_func=lambda value:'Automatic (any bank, experimental)' if value=='auto' else 'Selected bank layout',key='ocr_layout')
            st.caption('Use clear, upright statement pages with readable column headings. Every OCR result is an editable draft; unsupported pages stop conversion rather than being skipped.')
        st.caption('Up to 20 MB. Text PDFs: 200 pages maximum. OCR: 12 pages maximum per upload; larger scans need splitting first.')
        with st.form('extract_form'):
            uploaded = st.file_uploader('Choose a PDF statement',type=['pdf'],key='pdf_upload')
            password = st.text_input('PDF password (if protected)',type='password',key='pdf_password')
            submit = st.form_submit_button('Extract transactions',type='primary',width='stretch')
        if submit:
            if uploaded is None:
                st.error('Choose a PDF statement first.')
            elif uploaded.size > MAX_BYTES:
                st.error('The upload limit is 20 MB.')
            else:
                data = uploaded.getvalue()
                if not data.startswith(b'%PDF-'):
                    st.error('Please choose a valid PDF statement.')
                else:
                    run_extraction(data,password,selected,mode=='Scanned PDF (OCR)',ocr_layout=ocr_layout)
                    if state.get('result'):st.rerun()
    if st.button('Try a demonstration',width='stretch'):
        run_extraction(example_pdf(),demonstration=True)
        if state.get('result'):st.rerun()
    st.caption('The demonstration contains invented transactions. Your statements are never used as public examples.')
    cols = st.columns(3)
    with cols[0]:
        st.markdown('### 01 · Bring your statement')
        st.write('Choose your bank and upload a digital or scanned PDF. Enter a password only if the PDF needs one.')
    with cols[1]:
        st.markdown('### 02 · Check and classify')
        st.write('Review balance checks and assign the exact ledger names used in your Tally company.')
    with cols[2]:
        st.markdown('### 03 · Take your files')
        st.write('Download the original extraction, normalized CSV and balanced Tally XML vouchers.')
    st.stop()

result = state['result']
meta,rows = result['metadata'],result['transactions']
is_ocr = bool(meta.get('ocr'))
if state.get('demonstration'):
    st.info('Demonstration only — these transactions are invented.')
review_title,another_pdf = st.columns([3,1])
review_title.subheader('2. Review transactions')
if another_pdf.button('Extract another PDF',key='another_top',width='stretch'):
    new_statement()
st.write(f'**{meta["bank"]}** · {meta["pages"]} page(s) · {meta.get("extraction","PDF extraction")}')
receipts,payments = totals(rows)
checks = balance_checks(result)
issue_statuses = {'Balance mismatch','Invalid financial fields','Review financial fields'}
issue_ids = {i for i,status in enumerate(checks,1) if status in issue_statuses}
mapped = sum(bool(row.get('ledger','').strip()) for row in rows)
metrics = st.columns(3)
metrics[0].metric('Transactions',f'{len(rows):,}')
metrics[1].metric('Total receipts','Needs correction' if receipts is None else f'₹{receipts:,.2f}')
metrics[2].metric('Total payments','Needs correction' if payments is None else f'₹{payments:,.2f}')
mapping_metrics = st.columns(2)
mapping_metrics[0].metric('Ledgers assigned',f'{mapped:,} / {len(rows):,}')
mapping_metrics[1].metric('Financial issues',str(len(issue_ids)))
with st.container(border=True):
    st.markdown('#### Balance reconciliation')
    start,end = st.columns(2)
    opening = meta.get('opening')
    start.write(f'**Opening balance:** {opening if opening not in (None, "") else "Not independently available"}')
    last = rows[-1] if rows else {}
    end.write(f'**Closing balance:** {last.get("closing", "—")} {last.get("balance_side", "")}')
    if issue_ids:
        st.warning(f'{len(issue_ids)} entries need financial review. Use the review filter below to find them.')
        if st.button('Go to first financial issue'):
            state['search'] = ''
            state['type_filter'] = 'All'
            state['review_filter'] = 'Financial issues'
            state['page'] = 1
            st.rerun()
    else:
        st.success(f'{checks.count("Matches"):,} running-balance checks match. Compare the row count and first balance with your PDF as well.')
    st.caption('Previous balance + receipts − payments = closing balance. An unavailable opening balance leaves the first row unchecked; matching arithmetic cannot detect every omitted or misread entry.')
if is_ocr:
    st.warning('OCR review required. Compare every entry, the first balance, and the total row count with the original PDF. A matching balance chain cannot prove that all dates or narrations are correct.')
if result['warnings']:
    with st.expander(f'Review notices ({len(result["warnings"])})',expanded=len(result['warnings'])<=3):
        for notice in result['warnings']:st.write('• '+notice['message'])

with st.container(border=True):
    st.subheader('Tally ledger mapping')
    left,right = st.columns(2)
    bank_ledger = left.text_input('Bank ledger',value='Bank Account',key='bank_ledger')
    counterparty = right.text_input('Default counterparty ledger',value='Suspense Account',key='counterparty')
    st.caption('Use exact ledger names from your Tally company. Individual entries may have their own counterparty ledger.')

left,right,review_col = st.columns([3,1,1.5])
search = left.text_input('Search transactions',key='search').strip().casefold()
kind = right.selectbox('Voucher type',['All','Receipt','Payment'],key='type_filter')
review_filter = review_col.selectbox('Review filter',['All entries','Financial issues','Unmapped ledgers'],key='review_filter')
all_editor_rows = editor_rows(rows)
for row,status in zip(all_editor_rows,checks):row['balance_check'] = status
filtered = [r for r in all_editor_rows if (kind=='All' or r['voucher_type']==kind)
            and (not search or search in ' '.join(str(v) for v in r.values()).casefold())
            and (review_filter=='All entries' or (review_filter=='Financial issues' and r['entry'] in issue_ids)
                 or (review_filter=='Unmapped ledgers' and not r['ledger']))]
with st.expander(f'Bulk ledger assignment · {len(filtered):,} matching entries'):
    st.write('Search a narration or choose filters above, then assign one ledger to all matching entries across every page. Save table edits first.')
    with st.form('bulk_mapping'):
        ledger = st.text_input('Assign counterparty ledger',placeholder='For example: Bank Charges or Office Rent',key='bulk_ledger')
        overwrite = st.checkbox('Replace existing ledger assignments',value=False,key='bulk_overwrite')
        bulk_submit = st.form_submit_button('Apply ledger to matching entries')
    if bulk_submit:
        try:
            state['result'], count = apply_ledger(result,[r['entry'] for r in filtered],ledger,overwrite)
            state['revision'] += 1
            state['clear_review'] = True
            state['mapping_notice'] = f'Ledger assigned to {count:,} entries.'
            st.rerun()
        except ValueError as exc:st.error(str(exc))
if state.get('mapping_notice'):st.success(state.pop('mapping_notice'))
page_count = max(1,(len(filtered)+24)//25)
if state.get('page',1)>page_count:state['page']=1
page = st.selectbox('Page',list(range(1,page_count+1)),key='page')
page_rows = filtered[(page-1)*25:page*25]
st.caption(f'{len(filtered):,} matching entries · showing up to 25 per page. Exports always include all {len(rows):,} entries. Save edits before changing filters or pages.')
if page_rows:
    disabled = ['entry','page','balance_check'] + ([] if is_ocr else ['date','voucher_type','amount','closing','balance_side','verified'])
    with st.form(f'edit_{state["revision"]}_{page}_{kind}_{search}_{review_filter}'):
        edited = st.data_editor(page_rows,hide_index=True,width='stretch',row_height=50,
            disabled=disabled,num_rows='fixed',key=f'editor_{state["revision"]}_{page}_{kind}_{search}_{review_filter}',
            column_config={
                'entry':st.column_config.NumberColumn('#',width='small'),
                'date':st.column_config.TextColumn('Date (DD/MM/YYYY)',required=True),
                'description':st.column_config.TextColumn('Narration',width='large',required=True),
                'voucher_type':st.column_config.SelectboxColumn('Voucher',options=['Receipt','Payment'],required=True),
                'amount':st.column_config.TextColumn('Amount (₹)',required=True),
                'closing':st.column_config.TextColumn('Closing balance',required=True),
                'balance_side':st.column_config.SelectboxColumn('Balance side',options=['Cr','Dr'],required=True),
                'ledger':st.column_config.TextColumn('Counterparty ledger'),
                'verified':st.column_config.CheckboxColumn('Checked against PDF',help='Explicitly verify a row to resolve low-confidence OCR or other flagged financial fields.'),
                'page':st.column_config.NumberColumn('PDF page',width='small'),
                'balance_check':st.column_config.TextColumn('Balance check',width='medium'),
            })
        save = st.form_submit_button('Save reviewed entries',type='primary')
    if save:
        try:
            state['result'] = save_edits(result,edited)
            state['revision'] += 1
            state['clear_review'] = True
            st.rerun()
        except ValueError as exc:st.error(str(exc))
else:
    st.info('No entries match these filters.')

if is_ocr:
    if st.button('Sort all entries by printed date'):
        try:
            state['result'] = sort_by_date(result)
            state['revision'] += 1
            state['clear_review'] = True
            st.rerun()
        except ValueError:
            st.error('Correct all OCR dates to DD/MM/YYYY before sorting.')
    reviewed = st.checkbox('I checked every entry, the first balance, and the total row count against the PDF.',key='ocr_reviewed')
else:
    reviewed = False

st.subheader('3. Download your files')
if mapped < len(rows):
    st.warning(f'{len(rows)-mapped:,} entries use the default counterparty ledger. Assign individual ledgers above or confirm that the default ledger is suitable before importing.')
try:
    xml = export_ready(result,bank_ledger,counterparty,reviewed)
    block_reason = ''
except (ValueError,KeyError,TypeError) as exc:
    xml = b''
    block_reason = str(exc)
if block_reason:st.info(block_reason)
left,middle,right = st.columns(3)
left.download_button('Raw CSV',csv_bytes(result['raw'],RAW_FIELDS),'raw-transactions.csv','text/csv',width='stretch',on_click='ignore')
middle.download_button('Normalized CSV',csv_bytes(rows,NORMAL_FIELDS),'normalized-transactions.csv','text/csv',disabled=bool(block_reason),width='stretch',on_click='ignore')
right.download_button('Tally XML',xml,'tally_bank_import.xml','application/xml',disabled=bool(block_reason),type='primary',width='stretch',on_click='ignore')
st.caption('Raw CSV preserves the extraction. Normalized CSV uses the supplied five-column schema. Tally XML contains balanced Receipt and Payment vouchers.')
st.divider()
if st.button('Extract another PDF',key='another_bottom',width='stretch'):
    new_statement()
