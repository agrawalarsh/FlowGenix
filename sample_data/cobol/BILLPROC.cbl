      *================================================================*
      * PROGRAM  : BILLPROC                                           *
      * PURPOSE  : Read billing input, apply rates, write output file *
      *================================================================*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. BILLPROC.

       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT BILLING-INPUT  ASSIGN TO DD-RBILLIN
               ORGANIZATION IS SEQUENTIAL.
           SELECT RATE-TABLE     ASSIGN TO DD-RRATETBL
               ORGANIZATION IS SEQUENTIAL.
           SELECT BILLING-OUTPUT ASSIGN TO DD-RBILLOUT
               ORGANIZATION IS SEQUENTIAL.

       DATA DIVISION.
       FILE SECTION.
       FD  BILLING-INPUT.
       01  BILLING-REC.
           05 CUST-ID       PIC X(10).
           05 USAGE-AMT     PIC 9(7)V99.
           05 BILLING-DATE  PIC X(8).

       FD  RATE-TABLE.
       01  RATE-REC.
           05 RATE-CODE     PIC X(4).
           05 RATE-VALUE    PIC 9(5)V9999.

       FD  BILLING-OUTPUT.
       01  BILLING-OUT-REC.
           05 CUST-ID-OUT   PIC X(10).
           05 BILL-AMOUNT   PIC 9(9)V99.
           05 STATUS-FLAG   PIC X(1).

       WORKING-STORAGE SECTION.
       01 WS-EOF        PIC X VALUE 'N'.
       01 WS-BILL-AMT   PIC 9(9)V99 VALUE ZEROS.

       PROCEDURE DIVISION.
       0000-MAIN.
           OPEN INPUT  BILLING-INPUT
                INPUT  RATE-TABLE
                OUTPUT BILLING-OUTPUT.
           PERFORM 1000-PROCESS UNTIL WS-EOF = 'Y'.
           CLOSE BILLING-INPUT RATE-TABLE BILLING-OUTPUT.
           STOP RUN.

       1000-PROCESS.
           READ BILLING-INPUT
               AT END MOVE 'Y' TO WS-EOF
           END-READ.
           IF WS-EOF = 'N'
               PERFORM 2000-APPLY-RATE
               WRITE BILLING-OUT-REC
           END-IF.

       2000-APPLY-RATE.
           MOVE USAGE-AMT TO WS-BILL-AMT
           MOVE CUST-ID   TO CUST-ID-OUT
           MOVE WS-BILL-AMT TO BILL-AMOUNT
           MOVE 'A' TO STATUS-FLAG.
