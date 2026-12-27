"""Streamlit Community Cloud interface for Statement Studio."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import streamlit as st
from bank_profiles import BANK_PROFILES
from converter import extract_pdf, csv_bytes, NORMAL_FIELDS, RAW_FIELDS
from demo import example_pdf
from streamlit_review import editor_rows, save_edits, sort_by_date, export_ready, totals
from webapp import _CONVERSIONS, MAX_BYTES

st.set_page_config(page_title='Statement Studio | PDF to Tally',page_icon='📄',layout='wide')
st.markdown('''<style>
.stApp { color:#183d32; }
.block-container { max-width:1450px; padding-top:2.5rem; }
[data-testid="stMarkdownContainer"] p, label, input, button, textarea { font-size:1rem !important; }
h1 { font-size:2.7rem !important; letter-spacing:-.04em; }
h2 { font-size:1.65rem !important; }
[data-testid="stMetric"] { border:1px solid #d6e1d8; border-radius:16px; padding:18px; background:white; }
[data-testid="stMetricValue"] { font-size:1.8rem !important; }
[data-testid="stMetricValue"] p { font-size:1.6rem !important; }
[data-testid="stSidebar"] { border-right:1px solid #d6e1d8; }
[data-testid="stAlert"] p { line-height:1.6; }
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


def run_extraction(data, password='', selected='auto', scanned=False, demonstration=False):
    if not _CONVERSIONS.acquire(blocking=False):
        st.warning('Another statement is being processed. Please try again shortly.')
        return
    try:
        with st.spinner('Reading scanned pages with OCR…' if scanned else 'Extracting transactions and checking balances…'):
            result = extract_pdf(data,password=password,bank=selected,
                                 ocr_bank=selected if scanned else None)
        set_result(result,demonstration)
    except ValueError as exc:
        st.error(str(exc))
    except Exception:
        st.error('Extraction failed. Check the file, password, selected bank and extraction mode.')
    finally:
        _CONVERSIONS.release()


with st.sidebar:
    st.title('Statement Studio')
    st.caption('PDF → CSV → Tally XML')
    st.divider()
    st.subheader('Your statements, your control')
    st.write('PDFs are sent to this app’s server for conversion. The application does not save uploaded PDFs or conversion results to a database or file library.')
    st.caption('Current results stay in your browser session. Choose New statement to clear them. Hosting-provider infrastructure is outside the app’s retention controls.')
    st.divider()
    with st.expander('Tally import guide'):
        st.write('Use exact ledger names from your Tally company. Back up the company, ensure both ledgers exist, and import the XML as vouchers. Review the result. Importing a statement twice can create duplicates.')
        st.caption('Live import into Tally has not been tested here.')
    if state.get('result') and st.button('New statement',width='stretch'):
        state.pop('result',None)
        state['clear_upload'] = True
        state['clear_review'] = True
        state['revision'] += 1
        st.rerun()

st.caption('LESS DATA ENTRY. MORE CLARITY.')
st.title('From statement to Tally.')
st.write('Convert bank statements, review the entries, and download your accounting files.')

names = {'auto':'Auto-detect bank',**{key:value['name'] for key,value in BANK_PROFILES.items()},'general':'General (Experimental)'}
with st.container(border=True):
    st.subheader('Choose your bank')
    selected = st.selectbox('Bank',list(names),format_func=names.get,key='bank',disabled=bool(state.get('result')))
    if selected == 'general':
        st.warning('Experimental column detection for other text-based banks. Check every entry, row count and total. General mode does not include OCR.')
    elif selected == 'auto':
        st.caption('Detects supported text layouts. For scanned pages, select the bank first.')
    else:
        capability = 'Text extraction and OCR review' if BANK_PROFILES[selected]['text'] else 'OCR review profile; other text layouts are not verified'
        st.caption(f'{capability}. Support is for the supplied layouts; other templates may need an adapter.')
    with st.expander('Supported banks and layouts'):
        st.write('**Verified text layouts:** '+', '.join(p['name'] for p in BANK_PROFILES.values() if p['text']))
        st.write('**OCR review:** all 12 banks listed above. Check and correct OCR fields against the PDF before export.')

if not state.get('result'):
    with st.container(border=True):
        st.subheader('1. Upload your statement')
        options = ['Text-based PDF','Scanned PDF (OCR)'] if selected in BANK_PROFILES else ['Text-based PDF']
        default_mode = 1 if selected in BANK_PROFILES and not BANK_PROFILES[selected]['text'] else 0
        mode = st.radio('Extraction mode',options,index=default_mode,horizontal=True,key=f'mode_{selected}')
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
                    run_extraction(data,password,selected,mode=='Scanned PDF (OCR)')
                    if state.get('result'):st.rerun()
    if st.button('Try a demonstration',width='stretch'):
        run_extraction(example_pdf(),demonstration=True)
        if state.get('result'):st.rerun()
    st.caption('The demonstration contains invented transactions. Your statements are never used as public examples.')
    st.stop()

result = state['result']
meta,rows = result['metadata'],result['transactions']
is_ocr = bool(meta.get('ocr'))
if state.get('demonstration'):
    st.info('Demonstration only — these transactions are invented.')
st.subheader('2. Review transactions')
st.write(f'**{meta["bank"]}** · {meta["pages"]} page(s) · {meta.get("extraction","PDF extraction")}')
receipts,payments = totals(rows)
metrics = st.columns(3)
metrics[0].metric('Transactions',f'{len(rows):,}')
metrics[1].metric('Total receipts','Needs correction' if receipts is None else f'₹{receipts:,.2f}')
metrics[2].metric('Total payments','Needs correction' if payments is None else f'₹{payments:,.2f}')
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

left,right = st.columns([3,1])
search = left.text_input('Search transactions',key='search').strip().casefold()
kind = right.selectbox('Voucher type',['All','Receipt','Payment'],key='type_filter')
all_editor_rows = editor_rows(rows)
filtered = [r for r in all_editor_rows if (kind=='All' or r['voucher_type']==kind) and (not search or search in ' '.join(str(v) for v in r.values()).casefold())]
page_count = max(1,(len(filtered)+24)//25)
if state.get('page',1)>page_count:state['page']=1
page = st.selectbox('Page',list(range(1,page_count+1)),key='page')
page_rows = filtered[(page-1)*25:page*25]
st.caption(f'{len(filtered):,} matching entries · showing up to 25 per page. Exports always include all {len(rows):,} entries. Save edits before changing filters or pages.')
if page_rows:
    disabled = ['entry','page'] + ([] if is_ocr else ['date','voucher_type','amount','closing','balance_side','verified'])
    with st.form(f'edit_{state["revision"]}_{page}_{kind}_{search}'):
        edited = st.data_editor(page_rows,hide_index=True,width='stretch',row_height=50,
            disabled=disabled,num_rows='fixed',key=f'editor_{state["revision"]}_{page}_{kind}_{search}',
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
