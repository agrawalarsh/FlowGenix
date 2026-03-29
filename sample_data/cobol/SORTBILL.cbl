      *================================================================*
      * PROGRAM  : SORTBILL                                           *
      * PURPOSE  : Sort billing output by customer ID                 *
      *================================================================*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. SORTBILL.

       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT SORT-INPUT  ASSIGN TO DD-RBILLOUT
               ORGANIZATION IS SEQUENTIAL.
           SELECT SORT-OUTPUT ASSIGN TO DD-RBILLSRT
               ORGANIZATION IS SEQUENTIAL.
           SELECT SORT-WORK   ASSIGN TO DD-SORTWK01.

       DATA DIVISION.
       FILE SECTION.
       SD  SORT-WORK.
       01  SORT-REC.
           05 SK-CUST-ID    PIC X(10).
           05 SK-BILL-AMT   PIC 9(9)V99.
           05 SK-STATUS     PIC X(1).

       FD  SORT-INPUT.
       01  SI-REC           PIC X(22).

       FD  SORT-OUTPUT.
       01  SO-REC           PIC X(22).

       PROCEDURE DIVISION.
       0000-MAIN.
           SORT SORT-WORK
               ASCENDING KEY SK-CUST-ID
               USING  SORT-INPUT
               GIVING SORT-OUTPUT.
           STOP RUN.
