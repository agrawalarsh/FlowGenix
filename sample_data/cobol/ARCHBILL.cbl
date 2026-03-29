      *================================================================*
      * PROGRAM  : ARCHBILL                                           *
      * PURPOSE  : Archive processed billing records                  *
      *================================================================*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. ARCHBILL.

       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT BILLING-INPUT  ASSIGN TO DD-RBILLSRT
               ORGANIZATION IS SEQUENTIAL.
           SELECT ARCHIVE-OUT    ASSIGN TO DD-RBILLARC
               ORGANIZATION IS SEQUENTIAL.
           SELECT REJECT-OUT     ASSIGN TO DD-RBILLREJ
               ORGANIZATION IS SEQUENTIAL.

       DATA DIVISION.
       FILE SECTION.
       FD  BILLING-INPUT.
       01  BILL-REC.
           05 CUST-ID-IN     PIC X(10).
           05 BILL-AMT-IN    PIC 9(9)V99.
           05 STATUS-FLAG-IN PIC X(1).

       FD  ARCHIVE-OUT.
       01  ARC-REC           PIC X(22).

       FD  REJECT-OUT.
       01  REJ-REC           PIC X(22).

       WORKING-STORAGE SECTION.
       01 WS-EOF             PIC X VALUE 'N'.

       PROCEDURE DIVISION.
       0000-MAIN.
           OPEN INPUT  BILLING-INPUT
                OUTPUT ARCHIVE-OUT
                OUTPUT REJECT-OUT.
           PERFORM 1000-PROCESS UNTIL WS-EOF = 'Y'.
           CLOSE BILLING-INPUT ARCHIVE-OUT REJECT-OUT.
           STOP RUN.

       1000-PROCESS.
           READ BILLING-INPUT
               AT END MOVE 'Y' TO WS-EOF
           END-READ.
           IF WS-EOF = 'N'
               IF STATUS-FLAG-IN = 'A'
                   WRITE ARC-REC FROM BILL-REC
               ELSE
                   WRITE REJ-REC FROM BILL-REC
               END-IF
           END-IF.
