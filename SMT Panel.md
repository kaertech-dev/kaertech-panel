## **SMT Panel**

auto-print

remaining task:

\#---print button----

print logic

&#x09;--select customer(done) based on ini file

&#x09;--select model(done) based on ini file

&#x09;--qty(based on the user) not yet created

&#x09;-- the barcode logic must increment only. do not start with 0 when user change product and model



barcode logic

&#x09;--K1{VVJ=model\_code\_name}{6=year}{054=julian date}{0001=auto\_increment}

&#x09;

print button

&#x09;--autosaved add write into csv file based on the header provided



csv file format

&#x09;-- there's main tab that all barcode is recorded their. because that will be the basis on the barcode logic

&#x09;-- there's the tab that is based on product selected



csv header

&#x09;--pieces, model, first barcode, last barcode, date printed, printed by, remarks



tableWidget viewer

&#x09;--the this will lookup in the csv main tab. show only the total barcode per model

&#x09;--pieces(column 3), model(column 4), first barcode(Column 5), last barcode(column 6), date printed(column 7), printed by(column 8), remarks(column 10)



\#----add data button----

the user must login first if it is authorized or not. the password in the ini file must be bcrypt shown to not see by the other user on that credentials.



authorized person

&#x09;--check if the user is in that ini file

&#x09;--can add the data and add the data to the ini file

&#x09;--if the product has same name, just only add the model name(e.g. MotionS = EQM will becomd now MotionS = EQM, ESM)

&#x09;--if the user click lock tool button the product will not clear when user submit add data. unless they will unlock it.



admin person(not have yet .ui)

&#x09;-- can add authorized person and add to the autorized person



add data

&#x09;-- the add data must





update:

the active customer will now look in projectsdb.projects wherein the model is based on



query in getting active customer in projectsdb

SELECT schemadb FROM `projects` WHERE status = 'active'



in getting model:

query the selected customer

e.g. I select the customer kolibree

in kolibree schema theres cb1Ic\_depanel, cb1Ic\_panel, cb1Ic\_fvi, cb1\_depanel cb1\_panel, cb1\_progtest,



the cb1Ic and cb1 is the model, disregard its '\_depanel'



after clicking print, the data will also record in the \_panel(e.g. cb1Ic\_panel) because that is where it located. All \_panel has a header of panel\_sn(this is the printed data), po\_num(input), operator\_en(printed\_by), shift(dropdown), date\_time, series\_num(auto increment)



in summary

the changes is the customer dropdown is now based on database projectsdb.projects wherein the status is active

the model is based on the customer picked query the table in information\_schema and record the data in the \_panel(e.g. kolibree.cb1\_panel)



I hash the password in ini file to not read by someone who open the ini file. make the query externalize to change by me or my boss.



the rest is all good now. thank you, claude!

v1.0.1.2:
record database rewored panel serial

v1.0.1.5:
double checking inserted data in database

pyinstaller --windowed --add-data ".\authorized_person_login.ui;." --add-data ".\reprint_dialog.ui;." --add-data ".\rework.ui;." --add-data ".\smt_scanning_dashboard.ui;." --icon ".\kaertech_logo192 (1).ico" --name "smt panelv1.0.1.5"