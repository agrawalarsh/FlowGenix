      *================================================================*
      * PROGRAM  : RPTGEN                                             *
      * PURPOSE  : Generate billing summary report                    *
      *================================================================*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. RPTGEN.

       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT SORTED-INPUT  ASSIGN TO DD-RBILLSRT
               ORGANIZATION IS SEQUENTIAL.
           SELECT CUSTOMER-MASTER ASSIGN TO DD-RCUSTMST
               ORGANIZATION IS SEQUENTIAL.
           SELECT REPORT-OUTPUT  ASSIGN TO DD-RPTBILL
               ORGANIZATION IS SEQUENTIAL.

       DATA DIVISION.
       FILE SECTION.
       FD  SORTED-INPUT.
       01  SORTED-REC.
           05 CUST-ID-IN    PIC X(10).
           05 BILL-AMT-IN   PIC 9(9)V99.
           05 STATUS-IN     PIC X(1).

       FD  CUSTOMER-MASTER.
       01  CUST-REC.
           05 CUST-ID-MSTR  PIC X(10).
           05 CUST-NAME     PIC X(40).
           05 CUST-ADDR     PIC X(60).

       FD  REPORT-OUTPUT.
       01  REPORT-REC       PIC X(132).

       WORKING-STORAGE SECTION.
       01 WS-EOF            PIC X VALUE 'N'.
       01 WS-TOTAL-BILLS    PIC 9(11)V99 VALUE ZEROS.
       01 WS-LINE-COUNT     PIC 9(4)    VALUE ZEROS.

       PROCEDURE DIVISION.
       0000-MAIN.
           OPEN INPUT  SORTED-INPUT
                INPUT  CUSTOMER-MASTER
                OUTPUT REPORT-OUTPUT.
           PERFORM 1000-PROCESS UNTIL WS-EOF = 'Y'.
           PERFORM 9000-TOTALS.
           CLOSE SORTED-INPUT CUSTOMER-MASTER REPORT-OUTPUT.
           STOP RUN.

       1000-PROCESS.
           READ SORTED-INPUT
               AT END MOVE 'Y' TO WS-EOF
           END-READ.
           IF WS-EOF = 'N'
               ADD BILL-AMT-IN TO WS-TOTAL-BILLS
               ADD 1 TO WS-LINE-COUNT
               WRITE REPORT-REC
           END-IF.

       9000-TOTALS.
           MOVE WS-TOTAL-BILLS TO REPORT-REC
           WRITE REPORT-REC.
