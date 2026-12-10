panel



I commented the 4 first queries.



issuesv1.0.0.0:

reprint button, did not reprint the previous print.



changes:

access all in panel\_coding not in smt\_board\_copy

table header:

id Customer Customer Code Model Model Code Piece Per Panel Schema Table Depanel Bartender Print Copy



removed the inserting record in the smt\_print\_record.

instead of recording in the smt\_print\_record, record it in the schema.table\_panel using the query insert\_panel\_record

if user select active product and model, the it will look up now in the panel\_coding table and if the "Depanel header is based on in the depanel folder then print. if the depanel folder script change the "K1ENE61240001" ENE into its series, then the panel will not because it is the source of that code.



transition:

model\_name -> Model

product\_name -> Customer



change table:

projectsdb.projects\_copy -> projectsdb.projects



panel\_sn format

like in the depanel reading for the scanned panel



improvementv1.0.0.5:

customize reprint feature:

* 1 click = reprint the last print data
* 2 click = show reprint\_dialog.ui to input customize (start and end number panel sn to reprint)

check the input start and end input user to the database if the panel\_sn is there.

if panel\_sn user input is in the database, no need to record

else, record it in the database



improvementv1.0.0.6:

customize reprint feature:

dynamic input user. when user input starts with: K1DPM62330001, ends with K1DPM62330030, the the "DP"(Customer Code) and "M" will look up under (Model Code) in the database. it will now check its Schema and Table to check if that panel\_sn is actually in the "\_panel" database. and get its Print Copy if how the behaviour of the label will print. if that panel\_sn is already exist, print it. else, if not exist, record to that designated Schema and Table. just like I do in that code. thank you!!

